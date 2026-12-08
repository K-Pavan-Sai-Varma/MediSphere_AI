const chatApp = document.querySelector('.chat-app');
const sidebar = document.querySelector('#chat-sidebar');
const mobileMenuButton = document.querySelector('#mobile-menu');
const sidebarBackdrop = document.querySelector('#sidebar-backdrop');
const conversationList = document.querySelector('#conversation-list');
const historyEmpty = document.querySelector('#history-empty');
const conversationTitle = document.querySelector('#conversation-title');
const conversationScroll = document.querySelector('#conversation-scroll');
const welcomeScreen = document.querySelector('#welcome-screen');
const messageList = document.querySelector('#message-list');
const messageForm = document.querySelector('#message-form');
const messageInput = document.querySelector('#message-input');
const sendButton = document.querySelector('#send-message');
const deleteButton = document.querySelector('#delete-chat');
const characterCount = document.querySelector('#character-count');
const chatError = document.querySelector('#chat-error');
const privacyDialog = document.querySelector('#privacy-dialog');
const privacyForm = privacyDialog.querySelector('form');
const privacyCheckbox = document.querySelector('#privacy-acknowledge');
const privacyContinue = document.querySelector('#privacy-continue');
const privacyCancel = document.querySelector('#privacy-cancel');
const renameDialog = document.querySelector('#conversation-rename-dialog');
const renameForm = document.querySelector('#conversation-rename-form');
const renameInput = document.querySelector('#conversation-rename-input');
const renameError = document.querySelector('#conversation-rename-error');
const renameCancel = document.querySelector('#conversation-rename-cancel');
const renameSubmit = document.querySelector('#conversation-rename-submit');
const profileDialogForEscape = document.querySelector('#profile-dialog');
const mobileSidebarQuery = window.matchMedia('(max-width: 680px)');

const MAX_MESSAGE_LENGTH = 4000;
const MAX_TITLE_LENGTH = 200;
const MARKDOWN_TAGS = [
  'a', 'blockquote', 'br', 'code', 'del', 'em', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
  'hr', 'li', 'ol', 'p', 'pre', 'strong', 'table', 'thead', 'tbody', 'tr', 'th', 'td', 'ul'
];

let conversations = [];
let activeConversation = createDraftConversation();
let isSending = false;
let privacyAcknowledged = false;
let deferredConsentMessage = null;
let viewGeneration = 0;
let localMessageSequence = 0;
const drafts = new Map();
let renameTarget = null;

function createDraftConversation() {
  return {
    id: null,
    localKey: `draft-${Date.now()}-${Math.random().toString(36).slice(2)}`,
    title: 'New conversation',
    created_at: null,
    updated_at: null,
    messages: [],
    loaded: true,
    loading: false,
    pending: false,
    error: ''
  };
}

function conversationKey(conversation) {
  return conversation.id === null ? conversation.localKey : String(conversation.id);
}

function getConversationById(id) {
  return conversations.find((conversation) => String(conversation.id) === String(id));
}

function closeSidebar(restoreFocus = false) {
  const wasOpen = chatApp.classList.contains('is-sidebar-open');
  chatApp.classList.remove('is-sidebar-open');
  sidebar.inert = mobileSidebarQuery.matches;
  mobileMenuButton.setAttribute('aria-expanded', 'false');
  mobileMenuButton.setAttribute('aria-label', 'Open chat history');
  if (restoreFocus && wasOpen) mobileMenuButton.focus();
}

function toggleSidebar() {
  const isOpen = chatApp.classList.toggle('is-sidebar-open');
  sidebar.inert = mobileSidebarQuery.matches && !isOpen;
  mobileMenuButton.setAttribute('aria-expanded', String(isOpen));
  mobileMenuButton.setAttribute('aria-label', isOpen ? 'Close chat history' : 'Open chat history');
}

function syncSidebarMode() {
  if (mobileSidebarQuery.matches) {
    closeSidebar();
  } else {
    chatApp.classList.remove('is-sidebar-open');
    sidebar.inert = false;
  }
}

function updateHistory() {
  conversationList.replaceChildren();
  historyEmpty.hidden = conversations.length > 0;

  conversations.forEach((conversation) => {
    const item = document.createElement('li');
    item.className = 'conversation-item';

    const selectButton = document.createElement('button');
    selectButton.className = 'conversation-button';
    selectButton.type = 'button';
    selectButton.textContent = conversation.title || 'New conversation';
    selectButton.setAttribute('aria-current', String(conversation.id === activeConversation.id));
    selectButton.addEventListener('click', () => {
      void selectConversation(conversation);
      closeSidebar(true);
    });

    const actions = document.createElement('div');
    actions.className = 'conversation-actions';
    const menuButton = document.createElement('button');
    menuButton.className = 'conversation-menu-button';
    menuButton.type = 'button';
    menuButton.textContent = '⋯';
    menuButton.setAttribute('aria-label', `Actions for ${conversation.title || 'conversation'}`);
    menuButton.setAttribute('aria-haspopup', 'menu');
    menuButton.setAttribute('aria-expanded', 'false');
    menuButton.disabled = isSending;

    const menu = document.createElement('div');
    menu.className = 'conversation-menu';
    menu.setAttribute('role', 'menu');
    menu.hidden = true;
    const renameButton = document.createElement('button');
    renameButton.type = 'button';
    renameButton.textContent = 'Rename';
    renameButton.setAttribute('role', 'menuitem');
    renameButton.disabled = isSending;
    const removeButton = document.createElement('button');
    removeButton.type = 'button';
    removeButton.textContent = 'Delete';
    removeButton.className = 'conversation-menu-delete';
    removeButton.setAttribute('role', 'menuitem');
    removeButton.disabled = isSending;

    menuButton.addEventListener('click', () => {
      const opening = menu.hidden;
      menu.hidden = !opening;
      menuButton.setAttribute('aria-expanded', String(opening));
      if (opening) renameButton.focus();
    });
    renameButton.addEventListener('click', () => {
      menu.hidden = true;
      menuButton.setAttribute('aria-expanded', 'false');
      openRenameDialog(conversation);
    });
    removeButton.addEventListener('click', () => {
      menu.hidden = true;
      menuButton.setAttribute('aria-expanded', 'false');
      void deleteSavedConversation(conversation);
    });
    menu.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') {
        menu.hidden = true;
        menuButton.setAttribute('aria-expanded', 'false');
        menuButton.focus();
      }
    });

    menu.append(renameButton, removeButton);
    actions.append(menuButton, menu);
    item.append(selectButton, actions);
    conversationList.append(item);
  });
}

function createSafeMarkdownFragment(markdown) {
  if (!window.marked?.parse || !window.DOMPurify?.sanitize) return null;

  try {
    const html = window.marked.parse(markdown, { gfm: true, breaks: false });
    const fragment = window.DOMPurify.sanitize(html, {
      RETURN_DOM_FRAGMENT: true,
      ALLOWED_TAGS: MARKDOWN_TAGS,
      ALLOWED_ATTR: ['href', 'title', 'class'],
      ALLOW_DATA_ATTR: false,
      FORBID_TAGS: ['form', 'input', 'button', 'iframe', 'object', 'embed', 'style', 'svg', 'math']
    });
    if (!fragment || fragment.nodeType !== 11) return null;

    fragment.querySelectorAll('a').forEach((link) => {
      const href = link.getAttribute('href');
      if (!href) return;
      try {
        const target = new URL(href, window.location.href);
        const safeProtocol = ['http:', 'https:', 'mailto:'].includes(target.protocol);
        if (!safeProtocol) {
          link.removeAttribute('href');
          return;
        }
        if (target.protocol === 'http:' || target.protocol === 'https:') {
          link.setAttribute('target', '_blank');
          link.setAttribute('rel', 'noopener noreferrer');
        }
      } catch {
        link.removeAttribute('href');
      }
    });

    fragment.querySelectorAll('table').forEach((table) => {
      const wrapper = document.createElement('div');
      wrapper.className = 'markdown-table-wrap';
      table.before(wrapper);
      wrapper.append(table);
    });
    return fragment;
  } catch {
    return null;
  }
}

function createMessageRow(message) {
  const row = document.createElement('article');
  row.className = `message-row ${message.role === 'user' ? 'user-message' : 'assistant-message'}`;

  if (message.role === 'assistant') {
    const avatar = document.createElement('span');
    avatar.className = 'message-avatar';
    avatar.setAttribute('aria-hidden', 'true');
    avatar.textContent = 'MS';
    row.append(avatar);
  }

  const content = document.createElement('div');
  content.className = 'message-content';
  const author = document.createElement('span');
  author.className = 'message-author';
  author.textContent = message.role === 'user' ? 'You' : 'MediSphere AI';
  content.append(author);

  const bubble = document.createElement('div');
  bubble.className = 'message-bubble';
  if (message.role === 'assistant') {
    bubble.classList.add('markdown-body');
    const fragment = createSafeMarkdownFragment(String(message.content || ''));
    if (fragment) bubble.replaceChildren(fragment);
    else bubble.textContent = String(message.content || '');
  } else {
    bubble.textContent = String(message.content || '');
  }
  content.append(bubble);
  row.append(content);
  return row;
}

function createTypingRow(isLoadingHistory = false) {
  const row = document.createElement('div');
  row.className = 'message-row assistant-message';
  row.setAttribute('role', 'status');
  const avatar = document.createElement('span');
  avatar.className = 'message-avatar';
  avatar.setAttribute('aria-hidden', 'true');
  avatar.textContent = 'MS';
  const content = document.createElement('div');
  content.className = 'message-content';
  const author = document.createElement('span');
  author.className = 'message-author';
  author.textContent = 'MediSphere AI';
  const bubble = document.createElement('span');
  bubble.className = 'typing-bubble';
  bubble.append(document.createTextNode(isLoadingHistory ? 'Loading saved messages' : 'Thinking'));
  const dots = document.createElement('span');
  dots.className = 'typing-dots';
  dots.setAttribute('aria-hidden', 'true');
  for (let index = 0; index < 3; index += 1) dots.append(document.createElement('span'));
  bubble.append(dots);
  content.append(author, bubble);
  row.append(avatar, content);
  return row;
}

function renderConversation() {
  const messages = activeConversation?.messages || [];
  const hasMessages = messages.length > 0;
  welcomeScreen.hidden = hasMessages || Boolean(activeConversation?.loading);
  messageList.replaceChildren(...messages.map(createMessageRow));
  if (activeConversation?.loading) messageList.append(createTypingRow(true));
  else if (activeConversation?.pending) messageList.append(createTypingRow());

  conversationTitle.textContent = activeConversation?.title || 'New conversation';
  deleteButton.disabled = !activeConversation?.id || isSending;
  chatError.textContent = activeConversation?.error || '';
  chatError.hidden = !activeConversation?.error;
  updateHistory();
  updateComposer();
  requestAnimationFrame(() => {
    conversationScroll.scrollTop = conversationScroll.scrollHeight;
  });
}

function updateComposer() {
  const value = messageInput.value;
  characterCount.textContent = `${value.length} / ${MAX_MESSAGE_LENGTH}`;
  sendButton.disabled = isSending || value.trim().length === 0 || value.length > MAX_MESSAGE_LENGTH;
  messageInput.disabled = isSending;
  deleteButton.disabled = !activeConversation?.id || isSending;
  sendButton.setAttribute('aria-busy', String(isSending));
  sendButton.setAttribute('aria-label', isSending ? 'Sending message' : 'Send message');
  messageInput.setAttribute('aria-invalid', String(value.length > MAX_MESSAGE_LENGTH));
  messageInput.style.height = 'auto';
  messageInput.style.height = `${Math.min(messageInput.scrollHeight, 140)}px`;
}

function saveCurrentDraft() {
  if (!activeConversation) return;
  const key = conversationKey(activeConversation);
  if (messageInput.value) drafts.set(key, messageInput.value);
  else drafts.delete(key);
}

function restoreDraft(conversation) {
  messageInput.value = drafts.get(conversationKey(conversation)) || '';
  updateComposer();
}

function normalizeMessage(message) {
  return {
    id: message.id,
    conversation_id: message.conversation_id,
    role: message.role,
    content: message.content,
    created_at: message.created_at
  };
}

function isValidCreatedConversation(conversation) {
  return Number.isInteger(conversation?.id) && conversation.id > 0
    && (conversation.title === null || typeof conversation.title === 'string')
    && typeof conversation.created_at === 'string'
    && typeof conversation.updated_at === 'string';
}

function isValidChatResponse(response, conversationId, content) {
  const userMessage = response?.user_message;
  const assistantMessage = response?.assistant_message;
  return response?.conversation_id === conversationId
    && userMessage?.role === 'user'
    && userMessage.conversation_id === conversationId
    && typeof userMessage.id === 'number'
    && userMessage.content === content
    && typeof userMessage.created_at === 'string'
    && assistantMessage?.role === 'assistant'
    && assistantMessage.conversation_id === conversationId
    && typeof assistantMessage.id === 'number'
    && typeof assistantMessage.content === 'string'
    && assistantMessage.content.trim().length > 0
    && typeof assistantMessage.created_at === 'string';
}

async function selectConversation(conversation) {
  if (activeConversation === conversation) return;
  saveCurrentDraft();
  activeConversation = conversation;
  conversation.error = '';
  restoreDraft(conversation);
  const requestGeneration = ++viewGeneration;
  conversation.loading = true;
  renderConversation();

  try {
    const messages = await MediSphereAPI.listAllMessages(conversation.id);
    if (requestGeneration !== viewGeneration || activeConversation !== conversation) return;
    conversation.messages = messages
      .filter((message) => message.role === 'user' || message.role === 'assistant')
      .map(normalizeMessage);
    conversation.loaded = true;
    conversation.loading = false;
    renderConversation();
  } catch (error) {
    conversation.loading = false;
    if (requestGeneration !== viewGeneration || activeConversation !== conversation) return;
    conversation.error = error.message || 'Saved messages could not be loaded.';
    if (error.status === 404) {
      conversations = conversations.filter((item) => item !== conversation);
      activeConversation = createDraftConversation();
    }
    renderConversation();
  }
}

async function refreshConversations() {
  try {
    const items = await MediSphereAPI.listAllConversations();
    const existing = new Map(conversations.map((conversation) => [String(conversation.id), conversation]));
    conversations = items.map((item) => {
      const conversation = existing.get(String(item.id)) || {
        id: item.id,
        messages: [],
        loaded: false,
        loading: false,
        pending: false,
        error: ''
      };
      conversation.title = item.title || 'New conversation';
      conversation.created_at = item.created_at;
      conversation.updated_at = item.updated_at;
      return conversation;
    });
    if (activeConversation?.id !== null && activeConversation?.id !== undefined) {
      const activeItem = items.find((item) => String(item.id) === String(activeConversation.id));
      if (activeItem) {
        activeConversation.title = activeItem.title || 'New conversation';
        activeConversation.created_at = activeItem.created_at;
        activeConversation.updated_at = activeItem.updated_at;
        conversationTitle.textContent = activeConversation.title;
      }
    }
    updateHistory();
  } catch (error) {
    if (error.status !== 401) {
      if (activeConversation) activeConversation.error = error.message;
      if (activeConversation) renderConversation();
    }
  }
}

function openRenameDialog(conversation) {
  if (isSending) return;
  renameTarget = conversation;
  renameInput.value = conversation.title === 'New conversation' ? '' : (conversation.title || '');
  renameError.textContent = '';
  renameError.hidden = true;
  if (!renameDialog.open) renameDialog.showModal();
  renameInput.focus();
  renameInput.select();
}

async function renameSavedConversation(event) {
  event.preventDefault();
  if (isSending || renameSubmit.disabled) return;
  const conversation = renameTarget;
  if (!conversation) return;
  const title = renameInput.value.trim();
  if (!title || title.length > MAX_TITLE_LENGTH) {
    renameError.textContent = `Enter a title between 1 and ${MAX_TITLE_LENGTH} characters.`;
    renameError.hidden = false;
    renameInput.focus();
    return;
  }

  renameSubmit.disabled = true;
  renameSubmit.setAttribute('aria-busy', 'true');
  try {
    const updated = await MediSphereAPI.renameConversation(conversation.id, title);
    conversation.title = updated.title;
    conversation.updated_at = updated.updated_at;
    renameDialog.close('saved');
    updateHistory();
    if (activeConversation === conversation) renderConversation();
  } catch (error) {
    renameError.textContent = error.message || 'The title could not be updated. Please try again.';
    renameError.hidden = false;
  } finally {
    renameSubmit.disabled = false;
    renameSubmit.removeAttribute('aria-busy');
  }
}

async function deleteSavedConversation(conversation) {
  if (isSending) return;
  const confirmed = window.confirm(`Delete “${conversation.title || 'New conversation'}” and its messages? This cannot be undone.`);
  if (!confirmed) return;

  try {
    await MediSphereAPI.deleteConversation(conversation.id);
    conversations = conversations.filter((item) => item !== conversation);
    drafts.delete(conversationKey(conversation));
    if (activeConversation === conversation) {
      viewGeneration += 1;
      activeConversation = createDraftConversation();
      messageInput.value = '';
      closeSidebar();
    }
    updateHistory();
    renderConversation();
  } catch (error) {
    if (activeConversation === conversation) {
      conversation.error = error.message;
      renderConversation();
    }
  }
}

function startNewChat() {
  saveCurrentDraft();
  viewGeneration += 1;
  activeConversation = createDraftConversation();
  messageInput.value = '';
  closeSidebar();
  renderConversation();
  messageInput.focus();
}

function showPrivacyNoticeFor(message) {
  deferredConsentMessage = message;
  privacyCheckbox.checked = false;
  privacyContinue.disabled = true;
  privacyDialog.showModal();
}

function findPersistedPair(messages, content, previousIds) {
  for (let index = messages.length - 2; index >= 0; index -= 1) {
    const userMessage = messages[index];
    const assistantMessage = messages[index + 1];
    if (
      userMessage.role === 'user'
      && userMessage.content === content
      && !previousIds.has(String(userMessage.id))
      && assistantMessage.role === 'assistant'
    ) {
      return true;
    }
  }
  return false;
}

async function reconcileAfterAmbiguousFailure(conversation, content, previousIds) {
  if (!conversation.id) return false;
  const persistedMessages = await MediSphereAPI.listAllMessages(conversation.id);
  if (!findPersistedPair(persistedMessages, content, previousIds)) return false;
  conversation.messages = persistedMessages.map(normalizeMessage);
  conversation.loaded = true;
  conversation.pending = false;
  conversation.error = '';
  return true;
}

async function submitMessageText(content) {
  if (isSending) return;
  const text = content.trim();
  if (!text) return;
  if (text.length > MAX_MESSAGE_LENGTH) {
    activeConversation.error = `Messages must be ${MAX_MESSAGE_LENGTH} characters or fewer.`;
    renderConversation();
    return;
  }
  if (!MediSphereAPI.getToken()) {
    MediSphereAPI.redirectToLogin('sign-in-required');
    return;
  }
  if (!privacyAcknowledged) {
    showPrivacyNoticeFor(text);
    return;
  }

  const target = activeConversation;
  const originalDraftKey = conversationKey(target);
  const submittedText = text;
  const previousIds = new Set(target.messages.filter((message) => message.id !== undefined).map((message) => String(message.id)));
  const pendingMessage = {
    id: `pending-${++localMessageSequence}`,
    conversation_id: target.id,
    role: 'user',
    content: submittedText,
    pending: true
  };
  target.messages.push(pendingMessage);
  target.pending = true;
  target.error = '';
  isSending = true;

  if (activeConversation === target && messageInput.value.trim() === submittedText) {
    messageInput.value = '';
    drafts.delete(originalDraftKey);
  }
  renderConversation();

  try {
    if (target.id === null) {
      const created = await MediSphereAPI.createConversation();
      if (!isValidCreatedConversation(created)) {
        throw new MediSphereAPI.ApiError('The server returned an unexpected response.', 502);
      }
      target.id = created.id;
      target.title = created.title || 'New conversation';
      target.created_at = created.created_at;
      target.updated_at = created.updated_at;
      target.messages = [pendingMessage];
      target.isDraft = false;
      if (!conversations.some((conversation) => String(conversation.id) === String(target.id))) {
        conversations.unshift(target);
      }
      updateHistory();
      if (activeConversation === target) renderConversation();
    }

    pendingMessage.conversation_id = target.id;
    const result = await MediSphereAPI.sendMessage(target.id, submittedText);
    if (!isValidChatResponse(result, target.id, submittedText)) {
      throw new MediSphereAPI.ApiError('The server returned an unexpected response.', 502);
    }
    target.messages = target.messages.filter((message) => message !== pendingMessage);
    target.messages.push(normalizeMessage(result.user_message), normalizeMessage(result.assistant_message));
    target.pending = false;
    target.loaded = true;
    target.error = '';
    drafts.delete(conversationKey(target));
    if (activeConversation === target) renderConversation();
    await refreshConversations();
  } catch (error) {
    let reconciled = false;
    if (target.id !== null && (error.isNetworkError || (error.status !== null && error.status >= 500))) {
      try {
        reconciled = await reconcileAfterAmbiguousFailure(target, submittedText, previousIds);
      } catch {
        // Keep the original sanitized error and restore the draft below.
      }
    }
    if (!reconciled) {
      target.messages = target.messages.filter((message) => message !== pendingMessage);
      target.pending = false;
      drafts.set(conversationKey(target), submittedText);
      target.error = error.message || 'Your message could not be sent. Please try again.';
    }
    if (activeConversation === target) {
      if (!reconciled) {
        if (!messageInput.value) messageInput.value = submittedText;
        updateComposer();
      }
      renderConversation();
    }
  } finally {
    isSending = false;
    updateHistory();
    updateComposer();
    if (activeConversation === target) renderConversation();
  }
}

function handleMessageSubmit(event) {
  event.preventDefault();
  if (isSending) return;
  void submitMessageText(messageInput.value);
}

mobileMenuButton.addEventListener('click', toggleSidebar);
sidebarBackdrop.addEventListener('click', () => closeSidebar(true));
mobileSidebarQuery.addEventListener('change', syncSidebarMode);
document.querySelector('#new-chat').addEventListener('click', startNewChat);
deleteButton.addEventListener('click', () => {
  if (activeConversation?.id) void deleteSavedConversation(activeConversation);
});

messageInput.addEventListener('input', updateComposer);
messageInput.addEventListener('keydown', (event) => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    messageForm.requestSubmit();
  }
});
messageInput.addEventListener('blur', saveCurrentDraft);
messageForm.addEventListener('submit', handleMessageSubmit);

privacyCheckbox.addEventListener('change', () => {
  privacyContinue.disabled = !privacyCheckbox.checked;
});
privacyCancel.addEventListener('click', () => privacyDialog.close('cancel'));
privacyForm.addEventListener('submit', (event) => {
  if (!privacyCheckbox.checked) event.preventDefault();
});
privacyDialog.addEventListener('close', () => {
  const accepted = privacyDialog.returnValue === 'continue' && privacyCheckbox.checked;
  const pending = deferredConsentMessage;
  deferredConsentMessage = null;
  privacyCheckbox.checked = false;
  privacyContinue.disabled = true;
  if (accepted) {
    privacyAcknowledged = true;
    void submitMessageText(pending || messageInput.value);
  }
});

renameForm.addEventListener('submit', renameSavedConversation);
renameCancel.addEventListener('click', () => renameDialog.close('cancel'));
renameDialog.addEventListener('close', () => {
  renameTarget = null;
  renameError.textContent = '';
  renameError.hidden = true;
});

window.addEventListener('keydown', (event) => {
  if (event.key === 'Escape' && !profileDialogForEscape?.open) closeSidebar(true);
});

syncSidebarMode();
renderConversation();

if (!MediSphereAPI.getToken()) {
  MediSphereAPI.redirectToLogin('sign-in-required');
} else {
  void refreshConversations();
}

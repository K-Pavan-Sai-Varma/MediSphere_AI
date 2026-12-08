const authCard = document.querySelector('.auth-card');
const loginPanel = document.querySelector('#login-panel');
const registerPanel = document.querySelector('#register-panel');

function readMode() {
  return new URLSearchParams(window.location.search).get('mode') === 'register'
    ? 'register'
    : 'login';
}

function setMode(mode, options = {}) {
  const isRegister = mode === 'register';
  authCard.classList.toggle('is-register', isRegister);

  loginPanel.inert = isRegister;
  loginPanel.setAttribute('aria-hidden', String(isRegister));
  registerPanel.inert = !isRegister;
  registerPanel.setAttribute('aria-hidden', String(!isRegister));

  if (options.updateHistory) {
    const url = new URL(window.location.href);
    url.searchParams.set('mode', mode);
    window.history.pushState({ mode }, '', url);
  }

  if (options.focusHeading) {
    document.querySelector(isRegister ? '#register-title' : '#login-title').focus();
  }
}

setMode(readMode());

document.querySelectorAll('[data-switch-mode]').forEach((button) => {
  button.addEventListener('click', () => {
    setMode(button.dataset.switchMode, { updateHistory: true, focusHeading: true });
  });
});

window.addEventListener('popstate', () => {
  setMode(readMode());
});

document.querySelectorAll('[data-toggle-password]').forEach((button) => {
  button.addEventListener('click', () => {
    const input = document.getElementById(button.dataset.togglePassword);
    const shouldShow = input.type === 'password';
    input.type = shouldShow ? 'text' : 'password';
    button.setAttribute('aria-pressed', String(shouldShow));
    button.setAttribute('aria-label', shouldShow ? 'Hide password' : 'Show password');
  });
});

function showFieldError(input, message) {
  const error = document.getElementById(input.id + '-error');
  if (error) error.textContent = message;
  input.setAttribute('aria-invalid', String(Boolean(message)));
}

function showMessage(element, message, isError = false) {
  element.textContent = message;
  element.classList.toggle('is-error', isError);
}

function setFormLoading(form, isLoading, label) {
  const button = form.querySelector('.auth-submit');
  if (!button.dataset.idleLabel) {
    button.dataset.idleLabel = button.firstChild.textContent.trim();
  }
  button.disabled = isLoading;
  button.setAttribute('aria-busy', String(isLoading));
  button.firstChild.textContent = `${isLoading ? label : button.dataset.idleLabel} `;
  button.querySelector('span').hidden = isLoading;
}

function isValidEmail(value) {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value);
}

function validateEmail(input) {
  const value = input.value.trim();
  if (!value) {
    showFieldError(input, 'Enter your email address.');
    return false;
  }
  if (!isValidEmail(value)) {
    showFieldError(input, 'Enter a valid email address, such as you@example.com.');
    return false;
  }
  showFieldError(input, '');
  return true;
}

function validateLogin() {
  const identifier = document.querySelector('#login-email');
  const password = document.querySelector('#login-password');
  const identifierValid = Boolean(identifier.value.trim());
  showFieldError(identifier, identifierValid ? '' : 'Enter your email address or username.');
  const passwordValid = Boolean(password.value);
  showFieldError(password, passwordValid ? '' : 'Enter your password.');
  return identifierValid && passwordValid;
}

function validateRegistration() {
  const name = document.querySelector('#register-name');
  const username = document.querySelector('#register-username');
  const email = document.querySelector('#register-email');
  const password = document.querySelector('#register-password');
  const confirmation = document.querySelector('#register-confirm-password');

  name.value = name.value.trim();
  const nameValid = name.value.length <= 120;
  showFieldError(name, nameValid ? '' : 'Full name must be 120 characters or fewer.');

  username.value = username.value.trim();
  let usernameMessage = '';
  if (username.value.length < 3 || username.value.length > 50) {
    usernameMessage = 'Choose a username between 3 and 50 characters.';
  }
  showFieldError(username, usernameMessage);

  const emailValid = validateEmail(email);

  let passwordMessage = '';
  if (!password.value) {
    passwordMessage = 'Create a password.';
  } else if (password.value.length < 8 || password.value.length > 128) {
    passwordMessage = 'Use a password between 8 and 128 characters.';
  }
  showFieldError(password, passwordMessage);

  let confirmationMessage = '';
  if (!confirmation.value) {
    confirmationMessage = 'Confirm your password.';
  } else if (confirmation.value !== password.value) {
    confirmationMessage = 'These passwords do not match.';
  }
  showFieldError(confirmation, confirmationMessage);

  return nameValid && !usernameMessage && emailValid && !passwordMessage && !confirmationMessage;
}

function focusFirstInvalid(form) {
  form.querySelector('[aria-invalid="true"]')?.focus();
}

function showRegistrationServerErrors(form, payload) {
  const messages = {
    username: 'Choose a username between 3 and 50 characters.',
    email: 'Enter a valid email address.',
    password: 'Use a password between 8 and 128 characters.',
    full_name: 'Full name must be 120 characters or fewer.'
  };
  const fields = {
    username: form.querySelector('#register-username'),
    email: form.querySelector('#register-email'),
    password: form.querySelector('#register-password'),
    full_name: form.querySelector('#register-name')
  };
  let firstInvalid = null;

  (Array.isArray(payload?.detail) ? payload.detail : []).forEach((error) => {
    const fieldName = Array.isArray(error.loc) ? error.loc[error.loc.length - 1] : null;
    const field = fields[fieldName];
    if (field) {
      showFieldError(field, messages[fieldName]);
      firstInvalid ||= field;
    }
  });

  if (firstInvalid) firstInvalid.focus();
  return Boolean(firstInvalid);
}

document.querySelectorAll('.auth-form-panel input').forEach((input) => {
  input.addEventListener('input', () => {
    showFieldError(input, '');
    const message = input.closest('.auth-form-panel').querySelector('.form-message');
    message.textContent = '';
    message.classList.remove('is-error');
  });
});

const loginForm = document.querySelector('#login-form');
const loginMessage = document.querySelector('#login-message');

loginForm.addEventListener('submit', async (event) => {
  event.preventDefault();
  showMessage(loginMessage, '');
  if (!validateLogin()) {
    showMessage(loginMessage, 'Check the highlighted fields and try again.', true);
    focusFirstInvalid(event.currentTarget);
    return;
  }

  const identifier = document.querySelector('#login-email').value.trim();
  const password = document.querySelector('#login-password').value;
  setFormLoading(loginForm, true, 'Signing in…');
  MediSphereAPI.clearToken();

  try {
    const response = await MediSphereAPI.request('/api/v1/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: new URLSearchParams({ username: identifier, password })
    }, false);

    if (response.status === 401) {
      showMessage(loginMessage, 'We could not sign you in with those details. Check your email or username and password.', true);
      return;
    }
    if (response.status === 422) {
      showMessage(loginMessage, 'Enter your email or username and password, then try again.', true);
      return;
    }
    if (response.status === 429) {
      showMessage(loginMessage, 'Too many sign-in attempts. Please wait before trying again.', true);
      return;
    }
    if (!response.ok) {
      showMessage(loginMessage, 'Sign-in is temporarily unavailable. Please try again.', true);
      return;
    }

    const result = await response.json();
    if (!result.access_token || result.token_type !== 'bearer') {
      showMessage(loginMessage, 'We could not verify your sign-in. Please try again.', true);
      return;
    }

    MediSphereAPI.setToken(result.access_token);
    const profileResponse = await MediSphereAPI.request('/api/v1/users/me');
    if (profileResponse.status === 401) {
      MediSphereAPI.clearToken();
      showMessage(loginMessage, 'Your sign-in could not be verified. Please try again.', true);
      return;
    }
    if (!profileResponse.ok) {
      MediSphereAPI.clearToken();
      showMessage(loginMessage, 'We could not load your account. Please try signing in again.', true);
      return;
    }

    window.location.assign('chat.html');
  } catch {
    MediSphereAPI.clearToken();
    showMessage(loginMessage, 'Unable to connect to MediSphere AI. Check that the API is running and try again.', true);
  } finally {
    setFormLoading(loginForm, false);
  }
});

const registerForm = document.querySelector('#register-form');
const registerMessage = document.querySelector('#register-message');

registerForm.addEventListener('submit', async (event) => {
  event.preventDefault();
  showMessage(registerMessage, '');
  if (!validateRegistration()) {
    showMessage(registerMessage, 'Check the highlighted fields and try again.', true);
    focusFirstInvalid(event.currentTarget);
    return;
  }

  const name = document.querySelector('#register-name').value.trim();
  const username = document.querySelector('#register-username').value.trim();
  const email = document.querySelector('#register-email').value.trim();
  const password = document.querySelector('#register-password').value;
  setFormLoading(registerForm, true, 'Creating account…');

  try {
    const response = await MediSphereAPI.request('/api/v1/users', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, email, password, full_name: name || null })
    }, false);

    const payload = await response.json().catch(() => ({}));
    if (response.status === 409) {
      showMessage(registerMessage, 'An account with that username or email already exists.', true);
      return;
    }
    if (response.status === 422) {
      const hasFieldErrors = showRegistrationServerErrors(registerForm, payload);
      showMessage(registerMessage, hasFieldErrors
        ? 'Review the highlighted fields and try again.'
        : 'Please check your account details and try again.', true);
      return;
    }
    if (response.status === 429) {
      showMessage(registerMessage, 'Too many account-creation attempts. Please wait before trying again.', true);
      return;
    }
    if (!response.ok) {
      showMessage(registerMessage, 'We could not create your account right now. Please try again.', true);
      return;
    }

    document.querySelector('#register-password').value = '';
    document.querySelector('#register-confirm-password').value = '';
    document.querySelector('#login-email').value = email;
    setMode('login', { updateHistory: true, focusHeading: true });
    showMessage(loginMessage, 'Your account is ready. Sign in to continue.');
  } catch {
    showMessage(registerMessage, 'Unable to connect to MediSphere AI. Check that the API is running and try again.', true);
  } finally {
    setFormLoading(registerForm, false);
  }
});

document.querySelector('#forgot-password').addEventListener('click', () => {
  const email = document.querySelector('#login-email');
  if (!email.value.trim()) {
    showFieldError(email, 'Enter your email address to continue.');
    email.focus();
    return;
  }
  if (!isValidEmail(email.value.trim())) {
    showFieldError(email, 'Enter a valid email address, such as you@example.com.');
    email.focus();
    return;
  }
  showMessage(loginMessage, 'Password recovery is not available yet.');
});

const notice = new URLSearchParams(window.location.search).get('notice');
if (notice === 'signed-out') {
  showMessage(loginMessage, 'You have been signed out.');
} else if (notice === 'session-expired') {
  showMessage(loginMessage, 'Your session expired. Please sign in again.', true);
}

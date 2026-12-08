const profileOpenButton = document.querySelector('#profile-open');
const profileDialog = document.querySelector('#profile-dialog');
const profileForm = document.querySelector('#profile-form');
const profileCloseButton = document.querySelector('#profile-close');
const profileCancelButton = document.querySelector('#profile-cancel');
const profileLogoutButton = document.querySelector('#profile-logout');
const profileNameInput = document.querySelector('#profile-name');
const profileEmailInput = document.querySelector('#profile-email');
const profileDobInput = document.querySelector('#profile-dob');
const profilePhoneInput = document.querySelector('#profile-phone');
const profileGenderInput = document.querySelector('#profile-gender');
const profileFormError = document.querySelector('#profile-form-error');
const profileSaveStatus = document.querySelector('#profile-save-status');

// This preview intentionally keeps profile data only for the current page session.
let savedProfile = {
  fullName: '',
  email: '',
  dateOfBirth: '',
  phoneNumber: '',
  gender: ''
};
let saveStatusTimer;

function populateProfileForm() {
  profileNameInput.value = savedProfile.fullName;
  profileEmailInput.value = savedProfile.email;
  profileDobInput.value = savedProfile.dateOfBirth;
  profilePhoneInput.value = savedProfile.phoneNumber;
  profileGenderInput.value = savedProfile.gender;
  clearProfileErrors();
}

function clearProfileErrors() {
  profileFormError.hidden = true;
  profileFormError.textContent = '';
  [profileNameInput, profileEmailInput, profileDobInput, profilePhoneInput, profileGenderInput].forEach((field) => {
    field.setCustomValidity('');
    field.removeAttribute('aria-invalid');
  });
}

function updateProfileAvatar() {
  const name = savedProfile.fullName.trim();
  if (!name) {
    profileOpenButton.replaceChildren();
    const icon = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    icon.setAttribute('viewBox', '0 0 24 24');
    icon.setAttribute('aria-hidden', 'true');
    const head = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
    head.setAttribute('cx', '12');
    head.setAttribute('cy', '8');
    head.setAttribute('r', '3.2');
    const shoulders = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    shoulders.setAttribute('d', 'M5.5 20c.8-3.5 3-5.2 6.5-5.2s5.7 1.7 6.5 5.2');
    icon.append(head, shoulders);
    profileOpenButton.append(icon);
    profileOpenButton.setAttribute('aria-label', 'Open profile settings');
    return;
  }

  const parts = name.split(/\s+/);
  const initials = parts.length > 1
    ? parts[0][0] + parts[parts.length - 1][0]
    : parts[0].slice(0, 2);
  profileOpenButton.textContent = initials.toLocaleUpperCase();
  profileOpenButton.setAttribute('aria-label', 'Open profile settings for ' + name);
}

async function openProfileDialog() {
  await profileLoadPromise;
  populateProfileForm();
  if (!profileDialog.open) profileDialog.showModal();
  profileOpenButton.setAttribute('aria-expanded', 'true');
  profileCloseButton.focus();
}

function closeProfileDialog() {
  if (profileDialog.open) profileDialog.close();
}

function showProfileStatus(message) {
  window.clearTimeout(saveStatusTimer);
  profileSaveStatus.textContent = message;
  profileSaveStatus.hidden = false;
  saveStatusTimer = window.setTimeout(() => {
    profileSaveStatus.hidden = true;
  }, 4200);
}

async function loadAuthenticatedProfile() {
  const token = MediSphereAPI.getToken();
  profileLogoutButton.hidden = !token;
  if (!token) return;

  try {
    const response = await MediSphereAPI.request('/api/v1/users/me');
    if (response.status === 401) {
      MediSphereAPI.redirectToLogin('session-expired');
      return;
    }
    if (!response.ok) {
      showProfileStatus('We could not load your account profile right now.');
      return;
    }

    const profile = await response.json();
    savedProfile = {
      fullName: profile.full_name || '',
      email: profile.email || '',
      dateOfBirth: '',
      phoneNumber: '',
      gender: ''
    };
    updateProfileAvatar();
  } catch {
    showProfileStatus('Unable to connect to your account. Check that the API is running.');
  }
}

const profileLoadPromise = loadAuthenticatedProfile();

function validateProfileForm() {
  clearProfileErrors();
  profileNameInput.value = profileNameInput.value.trim();
  profileEmailInput.value = profileEmailInput.value.trim();
  profilePhoneInput.value = profilePhoneInput.value.trim();

  if (!profileNameInput.value) {
    profileNameInput.setCustomValidity('Enter your full name.');
  }
  if (!profileEmailInput.value) {
    profileEmailInput.setCustomValidity('Enter your email address.');
  } else if (profileEmailInput.validity.typeMismatch) {
    profileEmailInput.setCustomValidity('Enter an email address in the format name@example.com.');
  }
  if (profilePhoneInput.value && !/^[0-9+().\s-]{7,20}$/.test(profilePhoneInput.value)) {
    profilePhoneInput.setCustomValidity('Enter 7–20 digits, spaces, or phone symbols.');
  }

  const fields = [profileNameInput, profileEmailInput, profileDobInput, profilePhoneInput, profileGenderInput];
  const invalidFields = fields.filter((field) => !field.validity.valid);
  invalidFields.forEach((field) => field.setAttribute('aria-invalid', 'true'));
  if (invalidFields.length) {
    profileFormError.textContent = 'Please check the highlighted fields and try again.';
    profileFormError.hidden = false;
    invalidFields[0].focus();
    invalidFields[0].reportValidity();
    return false;
  }
  return true;
}

profileOpenButton.addEventListener('click', openProfileDialog);
profileCloseButton.addEventListener('click', closeProfileDialog);
profileCancelButton.addEventListener('click', closeProfileDialog);
profileLogoutButton.addEventListener('click', () => {
  MediSphereAPI.redirectToLogin('signed-out');
});

profileDialog.addEventListener('close', () => {
  profileOpenButton.setAttribute('aria-expanded', 'false');
  profileOpenButton.focus();
});

profileDialog.addEventListener('click', (event) => {
  if (event.target !== profileDialog) return;
  const bounds = profileDialog.getBoundingClientRect();
  const clickedInside = event.clientX >= bounds.left && event.clientX <= bounds.right
    && event.clientY >= bounds.top && event.clientY <= bounds.bottom;
  if (!clickedInside) closeProfileDialog();
});

profileForm.addEventListener('input', clearProfileErrors);
profileForm.addEventListener('change', clearProfileErrors);

profileForm.addEventListener('submit', (event) => {
  event.preventDefault();
  if (!validateProfileForm()) return;

  savedProfile = {
    fullName: profileNameInput.value,
    email: profileEmailInput.value,
    dateOfBirth: profileDobInput.value,
    phoneNumber: profilePhoneInput.value,
    gender: profileGenderInput.value
  };
  updateProfileAvatar();
  closeProfileDialog();

  showProfileStatus('Profile changes saved for this session.');
});

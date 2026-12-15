const EMAIL_REGEX = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function isValidEmail(email) {
  return EMAIL_REGEX.test(String(email || '').trim());
}

export function validateLoginForm({ email, password }) {
  const errors = {};
  if (!isValidEmail(email)) {
    errors.email = 'Enter a valid email address.';
  }
  if (!password || password.length < 1) {
    errors.password = 'Password is required.';
  }
  return errors;
}

export function validateRegisterForm({ full_name, email, password, confirmPassword }) {
  const errors = {};
  if (!full_name || full_name.trim().length < 2) {
    errors.full_name = 'Full name must be at least 2 characters.';
  }
  if (!isValidEmail(email)) {
    errors.email = 'Enter a valid email address.';
  }
  if (!password || password.length < 8) {
    errors.password = 'Password must be at least 8 characters.';
  }
  if (password !== confirmPassword) {
    errors.confirmPassword = 'Passwords do not match.';
  }
  return errors;
}

export function validatePlayerForm(values) {
  const errors = {};
  if (!values.full_name || values.full_name.trim().length < 2) {
    errors.full_name = 'Player full name is required (min 2 characters).';
  }
  if (values.jersey_number !== '' && values.jersey_number !== null && values.jersey_number !== undefined) {
    const num = Number(values.jersey_number);
    if (!Number.isInteger(num) || num < 0 || num > 999) {
      errors.jersey_number = 'Jersey number must be an integer between 0 and 999.';
    }
  }
  if (!values.playing_role) {
    errors.playing_role = 'Select a playing role.';
  }
  return errors;
}

export function validateMatchForm(values) {
  const errors = {};
  if (!values.opponent_name || values.opponent_name.trim().length < 2) {
    errors.opponent_name = 'Opponent team name is required.';
  }
  if (!values.venue || values.venue.trim().length < 2) {
    errors.venue = 'Venue is required.';
  }
  if (!values.match_date) {
    errors.match_date = 'Match date & time is required.';
  }
  if (!values.format) {
    errors.format = 'Select a cricket format.';
  }
  return errors;
}

export function validateTrainingSessionForm(values) {
  const errors = {};
  if (!values.title || values.title.trim().length < 2) {
    errors.title = 'Session title is required.';
  }
  if (!values.session_date) {
    errors.session_date = 'Session date & time is required.';
  }
  if (!values.location || values.location.trim().length < 2) {
    errors.location = 'Location is required.';
  }
  return errors;
}

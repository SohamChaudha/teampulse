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
  if (!values.start_time) {
    errors.start_time = 'Start date & time is required.';
  }
  if (!values.end_time) {
    errors.end_time = 'End date & time is required.';
  }
  if (values.start_time && values.end_time && new Date(values.start_time) >= new Date(values.end_time)) {
    errors.end_time = 'End time must be after start time.';
  }
  if (!values.format) {
    errors.format = 'Select a cricket format.';
  }
  if (values.format === 'Custom') {
    const overs = Number(values.custom_overs);
    if (!Number.isInteger(overs) || overs < 1 || overs > 100) {
      errors.custom_overs = 'Custom overs must be between 1 and 100.';
    }
  }
  if (values.status === 'completed' && !values.result_type) {
    errors.result_type = 'Result type is required when completing a match.';
  }
  return errors;
}

export function validateTrainingSessionForm(values) {
  const errors = {};
  if (!values.title || values.title.trim().length < 2) {
    errors.title = 'Session title is required.';
  }
  if (!values.start_time) {
    errors.start_time = 'Start date & time is required.';
  }
  if (!values.end_time) {
    errors.end_time = 'End date & time is required.';
  }
  if (values.start_time && values.end_time && new Date(values.start_time) >= new Date(values.end_time)) {
    errors.end_time = 'End time must be after start time.';
  }
  if (!values.venue || values.venue.trim().length < 2) {
    errors.venue = 'Venue is required.';
  }
  return errors;
}

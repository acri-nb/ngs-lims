function showToast(message, type = '') {
  const wrap = document.getElementById('toastWrap');
  if (!wrap) return;

  const toast = document.createElement('div');
  toast.className = `toast show${type ? ` toast-${type}` : ''}`;
  toast.setAttribute('role', type === 'error' ? 'alert' : 'status');
  const icon = document.createElement('i');
  const iconClass = type === 'success'
    ? 'fa-check-circle'
    : type === 'error'
      ? 'fa-circle-exclamation'
      : 'fa-info-circle';
  icon.className = `fas ${iconClass}`;
  icon.setAttribute('aria-hidden', 'true');
  const messageSpan = document.createElement('span');
  messageSpan.textContent = message;
  toast.append(icon, messageSpan);
  wrap.appendChild(toast);
  window.setTimeout(() => toast.remove(), 5000);
}

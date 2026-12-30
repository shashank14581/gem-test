'use strict';
const formatMoney = new Intl.NumberFormat('en-IN', {style: 'currency', currency: 'INR'});
const paise = input => Math.round((Number(input.value) || 0) * 100);
const showMoney = value => formatMoney.format(value / 100);
document.querySelectorAll('[data-print]').forEach(button => button.addEventListener('click', () => window.print()));
function conditional(selector, fields, value) {
  const control = document.querySelector(selector);
  if (!control) return;
  function update() {
    const active = control.value === value;
    document.querySelectorAll(fields).forEach(label => {
      label.hidden = !active;
      const input = label.querySelector('input');
      input.disabled = !active;
      input.required = active;
    });
  }
  control.addEventListener('change', update);
  window.addEventListener('pageshow', update);
  update();
}
conditional('#rider', '[data-transport]', 'yes');
conditional('#method', '[data-upi]', 'UPI');

const admission = document.querySelector('.register-form');
if (admission) {
  function update() {
    const f = admission.elements;
    const monthly = paise(f.tuition) + (f.rider.value === 'yes' ? paise(f.transport) : 0);
    const total = 3 * monthly + paise(f.card) + paise(f.kit) + paise(f.exam);
    document.querySelector('#admission-total').textContent = 'Admission total · ' + showMoney(total);
    const [year, month] = f.start.value.split('-').map(Number);
    document.querySelector('#periods').textContent = month ? [0,1,2].map(i =>
      new Date(year, month - 1 + i, 1).toLocaleDateString('en-IN', {month:'short',year:'numeric'})
    ).join(' · ') : '';
  }
  admission.addEventListener('input', update);
  window.addEventListener('pageshow', update);
  update();
}
const collection = document.querySelector('#collection-form');
if (collection) {
  const allocations = [...collection.querySelectorAll('[data-student]')];
  const paid = collection.elements.amount;
  const sum = () => allocations.reduce((n, input) => n + paise(input), 0);
  function update() {
    const difference = paise(paid) - sum();
    document.querySelector('#allocated').textContent = 'Allocated ' + showMoney(sum()) +
      (difference ? ' · Difference ' + showMoney(difference) : '');
    paid.setCustomValidity(difference ? 'Enter the exact amount allocated across charges.' : '');
  }
  collection.querySelectorAll('[data-fill]').forEach(button => button.addEventListener('click', () => {
    const id = button.dataset.fill;
    allocations.forEach(input => {
      input.value = id === 'all' || id === input.dataset.student ? input.max : '';
    });
    paid.value = sum() ? (sum()/100).toFixed(2) : '';
    update();
  }));
  collection.addEventListener('input', update);
  window.addEventListener('pageshow', update);
  update();
}

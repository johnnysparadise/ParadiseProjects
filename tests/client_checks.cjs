const {
    JSDOM
} = require('jsdom');
const fs = require('fs');
const path = require('path');
const assert = require('node:assert/strict');
// Optional DOM tests: install jsdom and render fixtures as described in README.
const project = path.resolve(__dirname, '..');
const fixtures = process.argv[2] || path.join(project, 'test-results', 'client-html');
const source = fs.readFileSync(path.join(project, 'static', 'app.js'), 'utf8');
let checks = 0;

function page(name) {
    const dom = new JSDOM(fs.readFileSync(path.join(fixtures, name + '.html'), 'utf8'), {
        url: 'http://localhost.test/',
        runScripts: 'outside-only'
    });
    dom.window.HTMLElement.prototype.scrollIntoView = function() {};
    dom.window.eval(source);
    return dom.window;
}

function submit(w, selector) {
    const e = new w.Event('submit', {
        bubbles: true,
        cancelable: true
    });
    w.document.querySelector(selector).dispatchEvent(e);
    return e;
}

function result(label) {
    checks++;
    process.stdout.write('PASS ' + label + '\n');
} {
    const w = page('availability'),
        d = w.document;
    assert.equal(d.querySelector('#available-hours').textContent, '8');
    d.querySelectorAll('[name="available"]').forEach(x => {
        x.checked = false;
    });
    d.querySelector('[name="requested_hours"]').value = '8';
    const event = submit(w, '[data-availability-form]');
    assert(event.defaultPrevented);
    assert.match(d.querySelector('[data-form-error]').textContent, /at least/);
    result('Availability total and insufficient-hours client validation');
} {
    const w = page('availability'),
        d = w.document;
    d.querySelectorAll('[name="available"]').forEach(x => {
        x.checked = false;
    });
    d.querySelector('[name="requested_hours"]').value = '1';
    d.querySelector('[name="available"][value="0:1"]').checked = true;
    const event = submit(w, '[data-availability-form]');
    assert(event.defaultPrevented);
    assert.match(d.querySelector('[data-form-error]').textContent, /2 consecutive/);
    result('Short availability block blocked before submission');
} {
    const w = page('availability'),
        d = w.document;
    d.querySelectorAll('[name="available"]').forEach(x => {
        x.checked = false;
    });
    d.querySelector('[data-toggle-day="0"]').click();
    assert.equal(d.querySelector('#available-hours').textContent, '14.5');
    d.querySelector('[data-toggle-day="0"]').click();
    assert.equal(d.querySelector('#available-hours').textContent, '0');
    result('Day selection accounts for opening half-hour and five-hour evening');
} {
    const w = page('register'),
        d = w.document;
    for (const [name, value] of Object.entries({
            join_code: 'ABCDE12345',
            name: 'Test User',
            username: 'testuser',
            password: 'StrongSamplePass1',
            confirm_password: 'DifferentSample1'
        })) d.querySelector('[name="' + name + '"]').value = value;
    const event = submit(w, '[data-password-match]');
    assert(event.defaultPrevented);
    assert.match(d.querySelector('[data-form-error]').textContent, /do not match/);
    result('Password confirmation validated before submission');
} {
    const w = page('settings'),
        d = w.document;
    d.querySelector('[name="end_date"]').value = '2000-01-01';
    const event = submit(w, '[data-semester-form]');
    assert(event.defaultPrevented);
    assert.match(d.querySelector('[data-form-error]').textContent, /on or after/);
    result('Invalid semester date order blocked');
} {
    const w = page('coverage'),
        d = w.document;
    assert.equal(d.querySelector('#coverage-hours').textContent, '16');
    d.querySelector('[data-coverage-all="false"]').click();
    assert.equal(d.querySelector('#coverage-hours').textContent, '0');
    d.querySelector('[data-coverage-day="0"][data-select="true"]').click();
    assert.equal(d.querySelector('#coverage-hours').textContent, '87');
    result('Coverage totals and workstation/day controls');
} {
    const w = page('availability'),
        d = w.document;
    d.querySelectorAll('[name="available"]').forEach(x => {
        x.checked = false;
    });
    for (const v of ['0:1', '0:2']) d.querySelector('[name="available"][value="' + v + '"]').checked = true;
    d.querySelector('[name="requested_hours"]').value = '2';
    const event = submit(w, '[data-availability-form]');
    assert(!event.defaultPrevented);
    assert.equal(d.querySelector('[data-availability-form]').dataset.submitting, 'true');
    assert(d.querySelector('[data-availability-form] button[type="submit"]').disabled);
    result('Valid submission accepted and duplicate submission prevented');
} {
    const w = page('readonly'),
        d = w.document;
    assert.equal(d.querySelector('#available-hours').textContent, '8');
    assert.equal(d.querySelectorAll('[name="available"]:enabled').length, 0);
    assert.equal(d.querySelectorAll('form[data-availability-form] button[type="submit"]').length, 0);
    result('Supervisor availability view is read-only and shows saved total');
} {
    const w = page('supervisor_register'),
        d = w.document;
    assert.equal(d.querySelector('[name="join_code"]'), null);
    for (const [name, value] of Object.entries({
            name: 'New Supervisor',
            username: 'new_supervisor',
            password: 'StrongSamplePass1',
            confirm_password: 'DifferentSample1'
        })) {
        d.querySelector('[name="' + name + '"]').value = value;
    }
    const event = submit(w, '[data-password-match]');
    assert(event.defaultPrevented);
    assert.match(d.querySelector('[data-form-error]').textContent, /do not match/);
    result('Supervisor signup needs no join code and validates confirmation');
} {
    const w = page('account'),
        d = w.document;
    const form = d.querySelector('[name="action"][value="profile"]').closest('form');
    form.elements.name.value = 'Updated Supervisor';
    form.elements.username.value = 'updated_supervisor';
    form.elements.current_password.value = 'CurrentSamplePass1';
    const event = new w.Event('submit', {
        bubbles: true,
        cancelable: true
    });
    form.dispatchEvent(event);
    assert(!event.defaultPrevented);
    assert(form.querySelector('button[type="submit"]').disabled);
    result('Profile form submits independently of password-change form');
} {
    const w = page('account'),
        d = w.document;
    const form = d.querySelector('[data-password-match]');
    form.elements.current_password.value = 'CurrentSamplePass1';
    form.elements.password.value = 'NewSamplePass123';
    form.elements.confirm_password.value = 'DifferentSample1';
    const event = submit(w, '[data-password-match]');
    assert(event.defaultPrevented);
    assert.match(form.querySelector('[data-form-error]').textContent, /do not match/);
    result('Account password confirmation uses the correct form');
}
process.stdout.write(checks + ' JavaScript DOM checks passed.\n');

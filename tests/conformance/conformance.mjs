// Conformance checks: drive a live django-precognition server with the
// official `laravel-precognition` client and assert what the client sees.
//
// Usage: node conformance.mjs http://127.0.0.1:8000 [existing-post-id]
// Prints one line per check; exits non-zero if any check fails.

import assert from 'node:assert/strict';
import { client, createValidator } from 'laravel-precognition';

const base = process.argv[2];
const postId = process.argv[3] ?? '1';
if (!base) {
    console.error('usage: node conformance.mjs <base-url> [existing-post-id]');
    process.exit(2);
}
client.withBaseURL(base).fingerprintRequestsUsing(null);

/** Send one precognitive request; resolve to which callback the client fired. */
async function precog(method, url, data, config = {}) {
    const seen = { kind: null, errors: null, status: null };
    const record = (kind) => (response) => {
        seen.kind = kind;
        seen.status = response.status;
        seen.errors = response.data?.errors ?? null;
        return response;
    };
    await client[method](url, data, {
        ...config,
        onPrecognitionSuccess: record('success'),
        onValidationError: record('validation'),
        onForbidden: record('forbidden'),
        onNotFound: record('notFound'),
        onUnauthorized: record('unauthorized'),
    });
    return seen;
}

/** Touch `field`, validate the touched fields, and wait for the request to settle. */
function settle(validator, field) {
    return new Promise((resolve, reject) => {
        const timer = setTimeout(() => reject(new Error('validator never settled')), 5000);
        let started = false;
        validator.on('validatingChanged', () => {
            if (validator.validating()) started = true;
            else if (started) {
                clearTimeout(timer);
                resolve();
            }
        });
        validator.touch(field).validate();
    });
}

const checks = [];
const check = (name, fn) => checks.push([name, fn]);

// --- raw client ------------------------------------------------------------

check('forms CBV: valid data -> onPrecognitionSuccess', async () => {
    const r = await precog('post', '/posts/', { title: 'Hello', body: 'World' });
    assert.equal(r.kind, 'success');
    assert.equal(r.status, 204);
});

check('forms CBV: invalid data -> onValidationError with field errors', async () => {
    const r = await precog('post', '/posts/', { title: '' });
    assert.equal(r.kind, 'validation');
    assert.deepEqual(Object.keys(r.errors).sort(), ['body', 'title']);
    assert.ok(r.errors.title.every((m) => typeof m === 'string'));
});

check('forms CBV: `only` limits reported errors', async () => {
    const r = await precog('post', '/posts/', { title: 'Hello' }, { only: ['title'] });
    assert.equal(r.kind, 'success');
});

check('forms FBV decorator accepts the client\'s JSON body', async () => {
    assert.equal((await precog('post', '/fbv/', { title: 'Hi', body: 'There' })).kind, 'success');
    assert.equal((await precog('post', '/fbv/', {})).kind, 'validation');
});

check('DRF: nested errors use dot paths', async () => {
    const r = await precog('post', '/api/posts/', {
        title: 'Hi', body: 'b', address: { city: '', zip: 'abc' }, tags: ['ok', 'toolong'],
    });
    assert.equal(r.kind, 'validation');
    assert.deepEqual(Object.keys(r.errors).sort(), ['address.city', 'address.zip', 'tags.1']);
});

check('DRF: `only` with a nested path', async () => {
    const r = await precog('post', '/api/posts/', { address: { city: '', zip: '12345' } }, {
        only: ['address.zip'],
    });
    assert.equal(r.kind, 'success');
});

check('DRF: `only` with a wildcard path', async () => {
    const r = await precog('post', '/api/posts/', { tags: ['ok', 'toolong'] }, { only: ['tags.*'] });
    assert.equal(r.kind, 'validation');
    assert.deepEqual(Object.keys(r.errors), ['tags.1']);
});

check('DRF: PATCH validates partially', async () => {
    const r = await precog('patch', `/api/posts/${postId}/`, { body: 'changed' });
    assert.equal(r.kind, 'success');
});

check('DRF: permission denied -> onForbidden (precognition header present)', async () => {
    const r = await precog('post', '/api/protected/', { title: 'Hi', body: 'b' });
    assert.equal(r.kind, 'forbidden');
});

check('DRF: missing object -> onNotFound', async () => {
    const r = await precog('put', '/api/posts/999/', { title: 'Hi', body: 'b' });
    assert.equal(r.kind, 'notFound');
});

check('middleware guard: unsupported view answers as a precognition success', async () => {
    assert.equal((await precog('post', '/unmarked/', {})).kind, 'success');
});

check('non-precognitive request still reaches the view', async () => {
    const response = await client.post('/api/posts/', { title: 'Real', body: 'save' }, {
        precognitive: false,
    });
    assert.equal(response.status, 201);
});

// --- validator (what useForm uses under the hood) ---------------------------

check('validator: touched-field errors appear, then clear when fixed', async () => {
    let data = { title: '', body: '' };
    const v = createValidator((c) => c.post('/posts/', data), data).setTimeout(0);

    await settle(v, 'title');
    assert.deepEqual(Object.keys(v.errors()), ['title'], 'only the touched field is reported');

    data = { ...data, title: 'Fixed' };
    await settle(v, 'title');
    assert.equal(v.hasErrors(), false);
    assert.deepEqual(v.valid(), ['title']);
});

check('validator: nested DRF field', async () => {
    let data = { address: { city: '', zip: '1' } };
    const v = createValidator((c) => c.post('/api/posts/', data), data).setTimeout(0);

    await settle(v, 'address.zip');
    assert.deepEqual(Object.keys(v.errors()), ['address.zip']);

    data = { address: { city: '', zip: '12345' } };
    await settle(v, 'address.zip');
    assert.equal(v.hasErrors(), false);
});

// --- files: the client switches to multipart with bracket keys ------------

const file = (name, size = 4) => new File(['x'.repeat(size)], name, { type: 'image/png' });

check('multipart forms: bracket arrays and a file validate', async () => {
    const r = await precog('post', '/upload/', {
        name: 'Ann', avatar: file('a.png'), agree: true, tags: ['a', 'b'],
    });
    assert.equal(r.kind, 'success');
});

check('multipart forms: `false` checkbox stays false', async () => {
    const r = await precog('post', '/upload/', { name: 'Ann', avatar: file('a.png'), agree: false });
    assert.equal(r.kind, 'validation');
    assert.deepEqual(Object.keys(r.errors), ['agree']);
});

check('multipart DRF: nested fields and lists validate with dot-path errors', async () => {
    const r = await precog('post', '/api/upload/', {
        name: 'Ann', avatar: file('a.png'), agree: true,
        address: { city: 'Paris', zip: 'abc' }, tags: ['ok', 'toolong'],
    });
    assert.equal(r.kind, 'validation');
    assert.deepEqual(Object.keys(r.errors).sort(), ['address.zip', 'tags.1']);
});

check('multipart DRF: real submit receives the same structure', async () => {
    const response = await client.post('/api/upload/', {
        name: 'Ann', avatar: file('a.png'), agree: false,
        address: { city: 'Paris', zip: '75001' }, tags: ['ok'], docs: [file('d1.txt'), file('d2.txt')],
    }, { precognitive: false });
    assert.equal(response.status, 201);
    assert.deepEqual(response.data, {
        city: 'Paris', tags: ['ok'], agree: false, avatar: 'a.png', docs: ['d1.txt', 'd2.txt'],
    });
});

check('validator with validateFiles(): file errors on the touched field', async () => {
    const data = { name: 'Ann', avatar: file('big.png', 100), agree: true };
    const v = createValidator((c) => c.post('/upload/', data), data).setTimeout(0).validateFiles();
    await settle(v, 'avatar');
    assert.deepEqual(v.errors(), { avatar: ['Avatar too large.'] });
});

// --- formsets ----------------------------------------------------------------

check('formsets: row errors map to items.N.field', async () => {
    const r = await precog('post', '/orders/', {
        customer: 'Ann', items: [{ name: 'Pen', qty: 2 }, { name: '', qty: 99 }],
    });
    assert.equal(r.kind, 'validation');
    assert.deepEqual(Object.keys(r.errors).sort(), ['items.1.name', 'items.1.qty']);
});

check('validator: touching one formset row field', async () => {
    const data = { customer: '', items: [{ name: '', qty: 99 }] };
    const v = createValidator((c) => c.post('/orders/', data), data).setTimeout(0);
    await settle(v, 'items.0.qty');
    assert.deepEqual(Object.keys(v.errors()), ['items.0.qty']);
});

// ----------------------------------------------------------------------------

let failed = 0;
for (const [name, fn] of checks) {
    try {
        await fn();
        console.log(`ok   ${name}`);
    } catch (error) {
        failed++;
        console.log(`FAIL ${name}\n     ${String(error?.message ?? error).split('\n').join('\n     ')}`);
    }
}
console.log(`\n${checks.length - failed}/${checks.length} conformance checks passed`);
process.exit(failed ? 1 : 0);

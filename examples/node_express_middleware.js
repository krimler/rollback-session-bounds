/**
 * Express middleware for epoch-based rollback detection.
 *
 * Every response gets an X-Epoch header. Requests with a stale epoch
 * get a 409 response. Client updates its cached epoch and retries once.
 *
 * Usage:
 *   node node_express_middleware.js
 *   curl -H "X-Epoch: 0.0" http://localhost:3000/read/mykey
 */

const express = require('express');
const app = express();
app.use(express.json());

// Server state. In production, your consensus layer manages this.
let currentEpoch = { rc: 0, tid: 0 };
const store = { mykey: 'hello', config: 'v1' };

function formatEpoch(epoch) {
  return `${epoch.rc}.${epoch.tid}`;
}

function parseEpoch(str) {
  if (!str) return { rc: 0, tid: 0 };
  const [rc, tid] = str.split('.').map(Number);
  return { rc, tid };
}

function epochsEqual(a, b) {
  return a.rc === b.rc && a.tid === b.tid;
}

// Middleware: check epoch on every request, attach to every response.
app.use((req, res, next) => {
  const clientEpoch = parseEpoch(req.headers['x-epoch']);

  if (!epochsEqual(clientEpoch, currentEpoch)) {
    res.set('X-Epoch', formatEpoch(currentEpoch));
    return res.status(409).json({
      error: 'STALE_EPOCH',
      current_epoch: formatEpoch(currentEpoch),
    });
  }

  res.set('X-Epoch', formatEpoch(currentEpoch));
  next();
});

app.get('/read/:key', (req, res) => {
  const value = store[req.params.key];
  if (value === undefined) {
    return res.status(404).json({ error: 'not found' });
  }
  res.json({ key: req.params.key, value });
});

app.post('/write/:key', (req, res) => {
  store[req.params.key] = req.body.value;
  res.json({ key: req.params.key, value: req.body.value });
});

app.post('/admin/rollback/:checkpointId', (req, res) => {
  currentEpoch = {
    rc: currentEpoch.rc + 1,
    tid: parseInt(req.params.checkpointId),
  };
  res.json({ new_epoch: formatEpoch(currentEpoch) });
});

if (require.main === module) {
  app.listen(3000, () => {
    console.log('listening on :3000');
    console.log('try: curl -H "X-Epoch: 0.0" http://localhost:3000/read/mykey');
  });
}

module.exports = { app, parseEpoch, formatEpoch };


// --- Client example (using fetch) ---
//
// class EpochClient {
//   constructor(baseUrl) {
//     this.baseUrl = baseUrl;
//     this.epoch = '0.0';
//   }
//
//   async get(key) {
//     for (let attempt = 0; attempt < 2; attempt++) {
//       const resp = await fetch(`${this.baseUrl}/read/${key}`, {
//         headers: { 'X-Epoch': this.epoch },
//       });
//       this.epoch = resp.headers.get('X-Epoch') || this.epoch;
//       if (resp.status === 409) continue;
//       return resp.json();
//     }
//     throw new Error('failed after retry');
//   }
// }

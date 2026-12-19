#!/usr/bin/env node
const { spawnSync } = require('node:child_process');
const path = require('node:path');
const python = process.platform === 'win32' ? 'py' : 'python3';
const run = spawnSync(python, [path.join(__dirname, 'taskshift.py'), ...process.argv.slice(2)],
                      { stdio: 'inherit' });
if (run.error) console.error('Taskshift needs Python 3.10+ on PATH.', run.error.message);
process.exitCode = run.status ?? 1;

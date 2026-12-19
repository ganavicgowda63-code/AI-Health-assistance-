import { createApp } from './app.js';

const root = document.getElementById('root');
if (!root) throw new Error('index.html has no #root element');
createApp(root);

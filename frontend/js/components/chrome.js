// The status banner and the empty-state welcome of the chat page.
import { h } from '../dom.js';
import { icon } from '../icons.js';
import { emergencyText } from '../lib/emergency.js';

const isLocal = () => ['localhost', '127.0.0.1', '[::1]'].includes(window.location.hostname);

/** Tells the truth about the server: starting up, language model offline, or not reachable at all. Returns null when all is well. */
export function statusBanner(state, region) {
  if (state.status === 'loading' || state.status === 'ok') return null;
  if (state.status === 'down') {
    return h(
      'div',
      { class: 'banner warn', role: 'status' },
      icon('alert'),
      h(
        'div',
        {},
        h('p', {}, h('strong', {}, "Can't reach the assistant server."), ` Messages can't be answered until it is running. If this is an emergency, call ${emergencyText(region)} now.`),
        isLocal() &&
          h(
            'p',
            { class: 'dev-hint' },
            'Developer hint: start it with ',
            h('code', {}, 'python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --no-access-log'),
          ),
      ),
    );
  }
  if (state.status === 'warming') {
    return h(
      'div',
      { class: 'banner info', role: 'status' },
      h('span', { class: 'spinner', 'aria-hidden': 'true' }),
      h('p', {}, h('strong', {}, 'Starting up.'), ' The assistant is loading its models, so the first answer can be slow. Emergency help works right away.'),
    );
  }
  const c = state.health.components;
  const problems = [];
  if (c.language_model?.reachable === false || c.language_model?.model_installed === false) {
    problems.push('The AI model is not running, so answers will show text taken straight from trusted sources.');
  }
  if (c.language_model?.configured === false) {
    problems.push(
      c.language_model.fallback
        ? 'The AI writing service is not set up on this server, so answers are written by the local backup model when it is running.'
        : 'The AI writing service is not set up on this server, so answers show text taken straight from trusted sources.',
    );
  }
  if (c.retrieval_index?.present === false) problems.push('The knowledge index is missing, so health questions cannot be answered.');
  if (state.health.warmup_error) problems.push('The assistant had a problem while starting up.');
  if (problems.length === 0) return null;
  return h('div', { class: 'banner warn', role: 'status' }, icon('alert'), h('div', {}, problems.map((p) => h('p', {}, p)), h('p', {}, 'Emergency detection still works.')));
}

const EXAMPLES = [
  'What are the symptoms of asthma?',
  'I have been coughing and sneezing with a runny nose for three days',
  'What causes high blood pressure?',
  'Find hospitals near me',
];

export function welcome({ onPick, disabled }) {
  return h(
    'section',
    { class: 'welcome', 'aria-labelledby': 'welcome-title' },
    h('h2', { id: 'welcome-title' }, 'How can I help?'),
    h('p', {}, "I can explain health topics from public sources, check what you describe for emergency warning signs, and point you to the hospital search. I can't diagnose anything, book appointments or tell you which medicine to take."),
    h(
      'ul',
      { class: 'examples', 'aria-label': 'Examples you can try' },
      EXAMPLES.map((e) => h('li', {}, h('button', { type: 'button', class: 'chip-button', disabled, onclick: () => onPick(e) }, e))),
    ),
  );
}

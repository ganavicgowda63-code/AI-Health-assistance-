// One message of the conversation with the assistant, drawn from the server's answer.
//
// This file only displays. It never decides whether something is an emergency: the server's `status` and `emergency_detected` do that,
// and when the server says the emergency check could not run, the message says so and shows the numbers. A reply is never shown as
// "source-verified" unless the server returned the sources behind it.
import { h } from '../dom.js';
import { icon } from '../icons.js';
import { isDebug } from '../lib/debug.js';
import { toBlocks, humanize } from '../lib/text.js';
import { chatHospitals } from './chatHospitals.js';
import { hrefFor } from '../router.js';
import { callButtons, contactSources, contactsOf } from './emergencyParts.js';
import { dialButtons } from './emergency.js';
import { inline, sourceList, textBlock } from './replyParts.js';
import { notice, tag } from './ui.js';

/** "10:24 AM" under a message. */
function stamp(at) {
  if (!at) return null;
  const date = new Date(at);
  return h('time', { class: 'stamp', datetime: date.toISOString() }, date.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }));
}

function thinking() {
  const text = h('span', {}, 'Working on your message…');
  const box = h('div', { class: 'thinking', role: 'status' }, h('span', { class: 'dots', 'aria-hidden': 'true' }, h('i'), h('i'), h('i')), text);
  setTimeout(() => {
    if (box.isConnected) text.textContent = 'Still working. A first answer can take up to a minute.';
  }, 7000);
  return box;
}

function errorView(message, ctx) {
  const e = message.error;
  if (!e) return null;
  const retryable = e.kind !== 'invalid' && e.kind !== 'too_large';
  return h(
    'div',
    { class: `callout ${e.showEmergency ? 'danger' : 'warn'}`, role: 'alert' },
    h('p', { class: 'callout-title' }, icon('alert', 20), ` ${e.title}`),
    h('p', {}, e.message),
    e.showEmergency && dialButtons(ctx.region()),
    retryable && h('button', { type: 'button', class: 'btn small', onclick: () => ctx.onRetry(message.id) }, icon('refresh', 16), ' Try again'),
  );
}

/** What kind of reply this is, in the words of the task: taken from the server's `status` and `intent`, never from the text. */
export function categoryOf(reply) {
  if (reply.status === 'emergency_check_unavailable') return { tone: 'danger', label: 'Emergency check unavailable' };
  if (reply.status === 'emergency' || reply.status === 'emergency_clarification' || reply.intent === 'emergency_help') return { tone: 'danger', label: 'Emergency guidance' };
  if (reply.status === 'refused_safety') return { tone: 'warn', label: 'Not answered for safety reasons' };
  switch (reply.intent) {
    case 'symptom_report':
      return { tone: 'info', label: 'Symptom-related information' };
    case 'medical_question':
      return { tone: 'info', label: 'General medical information' };
    case 'hospital_search':
      return { tone: 'info', label: 'Hospital search guidance' };
    case 'appointment_request':
      return { tone: 'muted', label: 'Appointment request' };
    case 'specialist_question':
    case 'doctor_availability':
      return { tone: 'info', label: 'Doctors and specialists' };
    case 'visit_preparation':
      return { tone: 'info', label: 'Preparing for a visit' };
    default:
      return { tone: 'muted', label: 'General conversation' };
  }
}

/**
 * The server ends an answer with a plain-text "Sources:" list. The page shows the sources as structured data (with dates and licences),
 * so that paragraph is dropped, but only when it is exactly that list and the same sources came in the structured field. If the
 * wording ever changes, nothing is removed: the page shows the list twice rather than hiding a source.
 */
function withoutSourceParagraph(text, sources) {
  if (sources.length === 0) return text;
  const parts = String(text ?? '').replace(/\r\n?/g, '\n').trim().split(/\n{2,}/);
  const last = (parts[parts.length - 1] ?? '').split('\n');
  const isList = last[0] === 'Sources:' && last.length > 1 && last.slice(1).every((l) => /^\[\d+\] /.test(l));
  return isList ? parts.slice(0, -1).join('\n\n') : text;
}

const paragraphs = (text, sources) => toBlocks(withoutSourceParagraph(text, sources)).map((b) => textBlock(b, sources));

// ---------------------------------------------------------------- emergency
function emergencyContacts(reply, message) {
  const fromReply = contactsOf(reply.emergency_check?.emergency_contacts);
  return fromReply.length ? fromReply : contactsOf(message.assistance?.emergency_contacts);
}

function emergencyPanel(reply, message, ctx) {
  const contacts = emergencyContacts(reply, message);
  const needsMore = reply.status === 'emergency_clarification';
  const assistance = message.assistance;
  const instructions = Array.isArray(assistance?.instructions) ? assistance.instructions : [];
  return h(
    'div',
    { class: `callout ${needsMore ? 'warn' : 'danger'} emergency-panel`, role: 'alert' },
    h('p', { class: 'callout-title' }, icon('alert', 20), needsMore ? ' Is someone in danger right now?' : ' This may be an emergency'),
    h('p', { class: 'category' }, tag('danger', 'Emergency guidance')),
    h('p', { class: 'emergency-lead' }, "Call now. Don't wait to read the rest."),
    reply.emergency_check?.warning_signs?.length > 0 && h('p', { class: 'warning-sign' }, h('strong', {}, `Warning sign found: ${reply.emergency_check.warning_signs.join(', ')}`)),
    callButtons(contacts, ctx.region()),
    h('div', { class: 'emergency-text' }, paragraphs(reply.response ?? '', [])),
    instructions.length > 0 && h('div', {}, h('h3', {}, 'While you call'), h('ol', { class: 'list' }, instructions.map((t) => h('li', {}, t)))),
    contactSources(contacts),
    h('p', { class: 'note' }, 'You must make the call yourself: tapping a number only opens your phone.'),
    h(
      'div',
      { class: 'facility-actions' },
      h('a', { class: 'btn primary', href: hrefFor('emergency') }, icon('pin', 16), ' Emergency page: nearest hospitals'),
    ),
  );
}

function uncheckedPanel(reply, ctx) {
  return h(
    'div',
    { class: 'callout danger emergency-panel', role: 'alert' },
    h('p', { class: 'callout-title' }, icon('alert', 20), ' Your message could not be checked for emergency signs'),
    h('p', { class: 'category' }, tag('danger', 'Emergency check unavailable')),
    h('p', { class: 'emergency-lead' }, 'This is not an all-clear. If anyone may be in danger, call now.'),
    callButtons(contactsOf(reply.emergency_check?.emergency_contacts), ctx.region()),
    h('div', { class: 'emergency-text' }, paragraphs(reply.response ?? '', [])),
  );
}

// ---------------------------------------------------------------- what the language and model steps found
const REASONS = {
  low_confidence: 'it was not confident enough to name a category',
  model_unavailable: 'the model files were not available',
  ml_error: 'the model step failed',
};

function understoodView(u) {
  if (!u) return null;
  const affirmed = (u.symptoms ?? []).filter((s) => s.status === 'affirmed' && !s.negated);
  const absent = u.negated_symptoms ?? [];
  const lines = [];
  if (affirmed.length) lines.push(['Symptoms mentioned', affirmed.map((s) => s.name).join(', ')]);
  if (absent.length) lines.push(['Said not to be present', absent.map((s) => (typeof s === 'string' ? s : s.name)).join(', ')]);
  if (u.duration?.length) lines.push(['Duration', u.duration.join(', ')]);
  if (u.severity?.length) lines.push(['Severity', u.severity.join(', ')]);
  if (u.body_parts?.length) lines.push(['Body parts', u.body_parts.join(', ')]);
  if (lines.length === 0) return null;
  return h(
    'section',
    { class: 'understood', 'aria-label': 'What I understood' },
    h('h3', {}, 'What I understood from your message'),
    h('dl', { class: 'facts compact' }, lines.map(([k, v]) => h('div', { class: 'fact' }, h('dt', {}, k), h('dd', {}, v)))),
  );
}

/** The experimental symptom-category model: a category or an honest "no category", never a disease, never a percentage. */
function mlView(ml) {
  if (!ml || ml.status === 'skipped') return null;
  if (ml.status === 'used' && ml.category) {
    return h(
      'section',
      { class: 'ml-box', 'aria-label': 'Experimental symptom category' },
      h('p', {}, tag('warn', 'Experimental'), ' ', h('strong', {}, `Symptom category: ${humanize(ml.category)}`)),
      h('p', { class: 'note' }, 'This is a group of similar symptom descriptions, not a diagnosis and not a disease name. The model can be wrong and it has not been clinically validated.'),
    );
  }
  const why = REASONS[ml.reason] ?? 'it could not decide';
  return h(
    'section',
    { class: 'ml-box', 'aria-label': 'Experimental symptom category' },
    h('p', {}, tag('warn', 'Experimental'), ' ', h('strong', {}, 'No symptom category was given')),
    h('p', { class: 'note' }, `The experimental model held back because ${why}. That is expected for many descriptions. It does not mean anything about your health, and it is not a diagnosis.`),
  );
}

const COMPONENT_TEXT = {
  emergency: 'Emergency check',
  nlp: 'Language understanding',
  ml: 'Experimental symptom model',
  rag: 'Source search',
  llm: 'AI model',
};

function howMade(reply) {
  const c = reply.components;
  if (!c) return null;
  return h(
    'details',
    { class: 'how-made' },
    h('summary', {}, 'How this reply was made'),
    h('ul', {}, Object.entries(c).map(([k, v]) => h('li', {}, `${COMPONENT_TEXT[k] ?? humanize(k)}: ${humanize(v)}`))),
    typeof reply.elapsed_ms === 'number' && h('p', { class: 'note' }, `Took ${reply.elapsed_ms < 950 ? 'under a second' : `${(reply.elapsed_ms / 1000).toFixed(reply.elapsed_ms < 10_000 ? 1 : 0)} seconds`}.`),
  );
}

const located = new WeakSet(); // emergency replies for which the location was already requested

/** The search keeps what the person typed and found, so it is made once for each reply and reused when the reply is redrawn. */
function finder(message, ctx, options) {
  const cache = ctx.finders;
  let el = cache?.get(message.id);
  if (!el) {
    el = chatHospitals({ region: ctx.region, ...options });
    cache?.set(message.id, el);
  }
  return el;
}

function nextStep(reply, message, ctx) {
  const step = reply.next_step;
  if (step?.type !== 'hospital_search') return null;
  return [
    finder(message, ctx, { step }),
    !step.optional && h('div', { class: 'facility-actions' }, h('a', { class: 'btn', href: hrefFor('hospitals') }, icon('pin', 16), ' Find hospitals near me')),
  ];
}

/** One of the headed parts of a reply. Nothing is drawn when it has no content. */
function part(title, ...content) {
  const shown = content.flat().filter(Boolean);
  return shown.length === 0 ? null : h('section', { class: 'answer-section', 'aria-label': title }, h('h3', {}, title), shown);
}

/** The server's titled lists with these ids, in this order, each under a small heading unless `plain`. Citation markers link to the sources. */
function listsOf(sections, ids, sources, plain = null) {
  return ids.map((id) => {
    const s = sections.find((x) => x.id === id);
    if (!s) return null;
    return h('div', { class: 'answer-list' }, s.id !== plain && h('h4', {}, s.title), h('ul', { class: 'list' }, s.items.map((t) => h('li', {}, inline(t, sources)))));
  });
}

/** An ordinary reply in its parts: health information, symptoms and causes, emergency assessment, next steps. */
function replyParts(reply, sources) {
  const sections = Array.isArray(reply.sections) ? reply.sections : [];
  const about = reply.intent === 'symptom_report' || reply.intent === 'medical_question';
  const text = sections.length ? null : paragraphs(reply.response ?? '', sources);
  const intro = sections.find((s) => s.id === 'understanding');
  const assessment = reply.safety_notice && [
    reply.intent === 'symptom_report' && h('p', {}, 'No warning phrase was found in your message. This is not a complete medical safety assessment.'),
    h('p', { class: 'safety-notice' }, icon('shield', 14), ` ${reply.safety_notice}`),
  ];
  return [
    text ? (about ? part('Health information', text) : text) : part('Health information', listsOf(sections, ['information'], sources, 'information')),
    part('Symptoms and possible causes', intro?.items.map((t) => h('p', { class: 'para' }, t)), reply.intent === 'symptom_report' && understoodView(reply.understood), listsOf(sections, ['explanations', 'risk_factors'], sources)),
    part('Emergency assessment', assessment),
    part('Recommended next steps', listsOf(sections, ['precautions', 'see_doctor'], sources)),
  ];
}

/** Specialists and doctors. There is no verified doctor source, so no name, timing or slot is ever shown here. */
function careView(care) {
  if (!care) return null;
  return h(
    'section',
    { class: 'care-box', 'aria-label': 'Relevant doctors' },
    h('h3', {}, 'Relevant doctors'),
    care.specialties?.length > 0 &&
      h('dl', { class: 'facts compact' }, care.specialties.map((s) => h('div', { class: 'fact' }, h('dt', {}, 'Specialty people usually see'), h('dd', {}, s.because ? `${s.name} (for ${s.because})` : s.name)))),
    h('p', { class: 'care-unavailable' }, icon('info', 14), ` ${care.message}`),
    h('p', { class: 'note' }, care.note),
  );
}

/** Which model wrote the answer, when the server says so (Gemini or Claude, or the local model standing in for one). */
function writtenBy(reply) {
  const llm = reply.llm;
  if (!llm || llm.status !== 'ok' || !reply.answered) return null;
  const NAMES = { gemini: 'Google Gemini', anthropic: 'Claude' };
  const model = llm.model && isDebug() ? ` (${llm.model})` : '';
  const who = llm.fallback_from ? `the local model${model}, because ${NAMES[llm.fallback_from] ?? 'the usual model'} was not available` : `${NAMES[llm.provider] ?? 'an AI model'}${model}`;
  return h('p', { class: 'meta written-by' }, icon('info', 14), ` Written by ${who}, from the sources above. An AI model can make mistakes.`);
}

// ---------------------------------------------------------------- the whole reply
function replyView(message, ctx) {
  const reply = message.reply;
  const cat = categoryOf(reply);
  const sources = Array.isArray(reply.sources) ? reply.sources : [];
  const nodes = [];

  if (reply.status === 'emergency_check_unavailable') {
    nodes.push(uncheckedPanel(reply, ctx));
  } else if (cat.tone === 'danger') {
    nodes.push(emergencyPanel(reply, message, ctx));
    // below the alert, never inside it. For a physical emergency the browser is asked once for the location (it shows its own permission
    // question), so the nearest hospitals can be listed. After a self-harm message nothing is requested until the person presses the button.
    if (reply.status === 'emergency' && reply.next_step?.type === 'hospital_search') {
      const locate = !reply.emergency_check?.crisis && !located.has(reply);
      if (locate) located.add(reply);
      nodes.push(finder(message, ctx, { step: reply.next_step, emergency: true, locate, contacts: emergencyContacts(reply, message) }));
    }
  } else {
    nodes.push(h('p', { class: 'category' }, tag(cat.tone, cat.label), reply.degraded && [' ', tag('warn', 'Reduced mode')]));
    nodes.push(...replyParts(reply, sources));
    if (reply.requires_clarification && reply.clarification_question && !String(reply.response).includes(reply.clarification_question)) {
      nodes.push(h('p', { class: 'para' }, reply.clarification_question));
    }
    nodes.push(nextStep(reply, message, ctx));
    nodes.push(careView(reply.care));
    nodes.push(sourceList(sources, `msg-${message.id}`));
    if (reply.answered && sources.length === 0) {
      nodes.push(notice('warn', 'No sources came with this answer', 'Treat it as unverified. The sources section is empty because the server did not supply any.'));
    }
    if (sources.length > 0) nodes.push(h('p', { class: 'meta' }, icon('link', 14), ` Built from the ${sources.length} source${sources.length === 1 ? '' : 's'} above.`));
    nodes.push(writtenBy(reply));
    for (const w of reply.warnings ?? []) if (w.code !== 'unverified_source_dropped' || isDebug()) nodes.push(h('p', { class: 'note' }, icon('info', 14), ` ${w.message}`));
    if (isDebug()) nodes.push(mlView(reply.ml_classification));
  }
  if (reply.disclaimer) nodes.push(h('p', { class: 'disclaimer' }, reply.disclaimer));
  if (isDebug()) nodes.push(howMade(reply));
  nodes.push(stamp(message.at));
  return nodes;
}

/** ctx: { region(), onRetry(id), finders: Map }. */
export function renderMessage(message, ctx) {
  if (message.role === 'user') {
    return h(
      'article',
      { class: 'msg user', 'aria-label': 'You said' },
      h('div', { class: 'bubble' }, h('p', { class: 'user-text' }, message.text), stamp(message.at)),
      h('div', { class: 'avatar user', 'aria-hidden': 'true' }, icon('user', 22)),
    );
  }
  const reply = message.reply;
  const level = reply ? (categoryOf(reply).tone === 'danger' ? 'emergency' : 'none') : 'none';
  return h(
    'article',
    { id: `msg-${message.id}`, class: `msg assistant level-${level}`, 'aria-label': 'Assistant reply', 'aria-busy': message.state === 'pending' },
    h('div', { class: 'avatar', 'aria-hidden': 'true' }, icon('bot', 24)),
    h('div', { class: 'bubble' }, message.state === 'pending' && thinking(), message.state === 'error' && errorView(message, ctx), message.state === 'done' && replyView(message, ctx)),
  );
}

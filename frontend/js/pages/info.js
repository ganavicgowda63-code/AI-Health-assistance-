// Text pages. Everything here describes what the system really does: if the system changes, so must these words.
import { h } from '../dom.js';
import { hrefFor } from '../router.js';

function page(title, lead, ...children) {
  return {
    el: h(
      'div',
      { class: 'page prose' },
      h('div', { class: 'page-head' }, h('h1', { id: 'page-title', tabindex: '-1' }, title), lead && h('p', {}, lead)),
      children,
    ),
    destroy() {},
  };
}

function privacyList() {
  return h(
    'ul',
    {},
    h('li', {}, 'Your messages go to the server running this app so it can answer them. They are not saved there, and the conversation is gone when you close or reload the page.'),
    h('li', {}, 'If the person running this app has set it up to use Google Gemini or the Claude API from Anthropic, your question (or the symptoms picked out of your message) and the passages found for it are sent to Google or Anthropic to write the answer. E-mail addresses and long numbers are removed before anything is sent to Google, but names are not recognised, so leave personal details out. On the free tier of Gemini, Google may use what is sent to improve its products and people may read it; on a billed account Google says it does not use it that way. So that follow-up questions work, the server then also keeps your last few questions and the answers in memory, never on disk or in logs, and sends them with a follow-up question. They stay for an hour after your last message, even if you close the page, and are cleared at the next chat request the server handles after that, or when it restarts. Messages that set off the emergency alert are not sent or kept.'),
    h('li', {}, 'To keep a conversation going, the server remembers a session for a short time: how many turns there have been and the kind of the last message. It keeps no message text unless Gemini or the Claude API is in use, as described above. It also keeps the names of the symptoms it picked out, with how long and how strong, so that a follow-up such as "which specialist should I see" works without repeating them. That stays in memory only, for about an hour. Choosing "New chat" starts a fresh session.'),
    h('li', {}, 'The server does not write your messages or your location to its logs. It only records technical details like timing.'),
    h('li', {}, 'If the emergency rules flag a message, the page sends the same message once more to the emergency-assistance service on the same server, to get the numbers and instructions. That is not stored or logged either.'),
    h('li', {}, 'Your location is requested when you press a search button, and also when the chat detects emergency warning signs, so that nearby hospitals can be listed. Either way your browser asks you first and nothing is read unless you allow it. It is sent in the body of the request, used for that one search, and not stored, logged or put in a link. You can type an area, a city or a PIN code instead.'),
    h('li', {}, 'The hospital directory is stored on the server and searched there, so a position or PIN code for those searches is not passed to another service. If you type an area or a city instead of a PIN code, the server sends only those words to OpenStreetMap to find the place on the map. They are not stored or logged.'),
    h('li', {}, 'The separate search for pharmacies, clinics, dentists and labs uses live map services: the server sends a position rounded to about 100 m to OpenStreetMap services (or to Google, if the person running this app set that up). For speed it briefly remembers results for that rounded area.'),
    h('li', {}, "The optional map loads its pictures straight from OpenStreetMap's servers, which then see the area you are viewing."),
    h('li', {}, 'By default the AI model runs on the computer that hosts this app, not in a cloud AI service.'),
    h('li', {}, 'An account is optional. If you make one, the server keeps your name, your e-mail address and a scrambled (hashed) password. It never keeps your messages or your location with it.'),
    h('li', {}, "Your browser remembers your region choice and, only while you are logged in, a login cookie that the page's scripts cannot read. Logging out removes it."),
  );
}

export function aboutPage() {
  return page(
    'About HealthAssist AI',
    'A health information and care navigation assistant: it explains, it warns, it points you to care. It does not replace a doctor.',
    h(
      'section',
      {},
      h('h2', {}, 'Where the information comes from'),
      h(
        'p',
        {},
        'Answers are built only from a library of public health pages: WHO, the NHS, MedlinePlus and NIH question-and-answer text (46,862 passages). Each answer lists the passages it used, with the organisation, the link, and the date if one was recorded. If the library does not cover a question, the assistant says so instead of guessing. The library has no guidance specific to India.',
      ),
      h('p', {}, 'The hospital directory lists 63,763 records from OpenStreetMap and survey lists. All of them are unverified, and no hospital has confirmed that it is open, has space or can treat you.'),
    ),
    h(
      'section',
      {},
      h('h2', {}, 'How it works'),
      h(
        'ol',
        {},
        h('li', {}, h('strong', {}, 'Safety check first.'), ' Fixed rules look for emergency warning signs in your original message. No AI is involved, and nothing else runs before this check. The rules cover a small list of signs and can miss emergencies.'),
        h('li', {}, h('strong', {}, 'Understanding.'), ' Rules pick out the symptoms, how long, how severe, and what kind of message it is.'),
        h('li', {}, h('strong', {}, 'Retrieval.'), ' The assistant finds the passages most relevant to your question.'),
        h('li', {}, h('strong', {}, 'Writing and checking.'), ' An AI model writes a short answer using only those passages, and the answer is checked against them. Sentences the passages do not support are removed.'),
        h('li', {}, h('strong', {}, 'Sources shown.'), ' You get the answer with the sources it came from. A reply with no sources is shown as unverified.'),
      ),
    ),
    h(
      'section',
      {},
      h('h2', {}, 'What it cannot do'),
      h(
        'ul',
        {},
        h('li', {}, 'It cannot diagnose. When you describe symptoms, an experimental model may name a symptom category, which is a group of similar descriptions and not a disease. It often gives no category at all.'),
        h('li', {}, 'It will not tell you which medicine or dose to take.'),
        h('li', {}, 'It cannot call emergency services, send, book or track an ambulance, or book an appointment.'),
        h('li', {}, 'It cannot tell you whether a hospital is open, has space or can treat you.'),
        h('li', {}, 'It can be incomplete or wrong, like any AI. Check anything important with a doctor or pharmacist.'),
      ),
    ),
    h('p', {}, h('a', { class: 'btn primary', href: hrefFor('assistant') }, 'Ask a Health Question')),
  );
}

const FAQ = [
  {
    q: 'What should I do in an emergency?',
    a: 'Call your local emergency number right away: the numbers for your region are in the footer of every page and on every emergency reply. Do not wait for this site to answer.',
  },
  {
    q: 'Can this site call an ambulance?',
    a: 'No. It cannot call, send, book or track an ambulance, and no ambulance service is connected. It shows the numbers to call yourself. 108 is an ambulance number in many Indian states but not all; 112 is the national emergency number.',
  },
  {
    q: 'Why does it ask for my location?',
    a: 'Only when you press a search button, to find the nearest hospitals. Your browser always asks you first. You can refuse and type an area, a city or a PIN code instead.',
  },
  {
    q: "My browser won't share my location",
    a: 'Browsers only share a location with secure pages (HTTPS, or localhost on your own computer) and only if you allowed it. Use the lock icon next to the address to change the permission, or type your area, city or PIN code instead.',
  },
  { q: 'Can it tell me what illness I have?', a: 'No. It gives general information from public sources. For symptoms it may name an experimental symptom category, which is not a diagnosis and not a disease.' },
  {
    q: 'Why do answers show sources?',
    a: 'So you can check them. Every statement comes from one of the pages listed under the answer, and "Show the passage used" shows the exact text it rests on.',
  },
  {
    q: 'The assistant says it cannot reach the server',
    a: 'The server that runs the AI is not answering. Try again in a moment. If it is urgent, do not wait: call the emergency number.',
  },
  {
    q: 'Do I need an account?',
    a: 'No. The assistant, the hospital search and the emergency numbers all work without one. An account only identifies you.',
  },
  {
    q: 'I forgot my password',
    a: 'Password reset by e-mail is not set up. Ask the person who runs this site to reset it.',
  },
  { q: 'Is what I type kept private?', a: ['Messages are not written to disk or to logs. Whether they are sent to an outside AI service depends on how this site is set up. The full list is on the ', h('a', { href: hrefFor('privacy') }, 'privacy page'), '.'] },
];

export function helpPage() {
  return page('Help', 'Quick answers to common questions.', h('div', { class: 'faq' }, FAQ.map((f) => h('details', {}, h('summary', {}, f.q), h('p', {}, f.a)))));
}

export function privacyPage() {
  return page('Privacy policy', 'What happens to what you type and where you are.', privacyList());
}

export function termsPage() {
  return page(
    'Terms and conditions',
    'The rules for using this site. Please read them with the disclaimer.',
    h(
      'section',
      {},
      h('h2', {}, 'What this service is'),
      h('p', {}, 'HealthAssist AI is an educational prototype that gives general health information from public sources, checks messages for a small list of emergency warning signs, and lists hospitals from a public directory. It is not a medical device, a clinic or an emergency service.'),
    ),
    h(
      'section',
      {},
      h('h2', {}, 'Not medical advice'),
      h('p', {}, 'Nothing here is a diagnosis, treatment plan or substitute for a doctor. Its emergency check uses simple rules and can miss emergencies. If you or someone else may be in danger, call your local emergency number (112 in India) yourself and do not wait for this site. See the ', h('a', { href: hrefFor('disclaimer') }, 'disclaimer'), '.'),
    ),
    h(
      'section',
      {},
      h('h2', {}, 'What this service does not provide'),
      h('ul', {}, h('li', {}, 'Calling, sending, booking or tracking an ambulance.'), h('li', {}, 'Booking or reserving an appointment.'), h('li', {}, 'Confirmation that any hospital is open, has beds or doctors, or can accept a patient.')),
    ),
    h(
      'section',
      {},
      h('h2', {}, 'Accuracy of the information'),
      h('p', {}, 'Answers are generated by an AI model from the passages it retrieved, and can be wrong or incomplete. Hospital records, phone numbers, distances and map data come from public sources that can be wrong or out of date. You use the information at your own risk and should confirm anything important with a qualified professional or the hospital.'),
    ),
    h(
      'section',
      {},
      h('h2', {}, 'Your use of the service'),
      h(
        'ul',
        {},
        h('li', {}, 'Do not enter other people\'s private information without their agreement.'),
        h('li', {}, 'Do not try to overload, probe or break the service. Requests are rate limited.'),
        h('li', {}, 'If you create an account, keep your password private. You are responsible for what is done with it.'),
        h('li', {}, 'When this site uses Google Gemini to write answers, it is only for people aged 18 or over, and nothing it writes is medical advice.'),
      ),
    ),
    h(
      'section',
      {},
      h('h2', {}, 'Sources and licences'),
      h('p', {}, 'Health text comes from WHO, the NHS, MedlinePlus and NIH, each shown with its source. Map and hospital data are from OpenStreetMap contributors (ODbL) and survey lists. Their own licences apply to that material.'),
    ),
    h(
      'section',
      {},
      h('h2', {}, 'Availability and changes'),
      h('p', {}, 'The service is provided as it is, with no promise that it will always be available or error free. It and these terms can change. To the extent the law allows, the people who run the service are not responsible for loss that results from using it or from being unable to use it.'),
    ),
    h('section', {}, h('h2', {}, 'Your data'), h('p', {}, 'How messages and locations are handled is described in the ', h('a', { href: hrefFor('privacy') }, 'privacy policy'), '.')),
  );
}

export function disclaimerPage() {
  return page(
    'Disclaimer',
    undefined,
    h(
      'p',
      {},
      'This is general health information, not medical advice or a diagnosis. It cannot replace a doctor. If you feel very unwell or symptoms get worse, seek medical care. In an emergency, call your local emergency number.',
    ),
    h(
      'p',
      {},
      'The information comes from public health sources and is summarised by an AI model, which can make mistakes. Opening hours, phone numbers and distances for nearby places come from map data that can be out of date, and distances are in a straight line. Call ahead when you can.',
    ),
    h('p', {}, 'The emergency check looks for a small list of warning signs with simple rules. It has not been clinically validated and can miss emergencies, so "no warning sign found" is never an all-clear.'),
  );
}

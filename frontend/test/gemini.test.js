// The chat when the server writes answers with Google Gemini: organised sections, specialists and doctors, the hospital search inside the chat.
import { screen, waitFor, within } from '@testing-library/dom';
import userEvent from '@testing-library/user-event';
import { fixture, mockGeolocation, mockServer, mountApp, setRegion } from './helpers.js';

const ASSISTANT = 'POST /api/assistant/message';
const NEARBY = 'POST /api/hospitals/nearby';
const EMERGENCY_NEARBY = 'POST /api/emergency/nearby-hospitals';
const GEMINI = { provider: 'gemini', model: 'gemini-3.5-flash-lite', status: 'ok', fallback_from: null, fallback_reason: null, cached: false };
const NO_DOCTOR = 'Currently, verified doctor information is unavailable. Please contact the hospital directly to confirm the appropriate specialist.';
const care = (specialties) => ({ available: false, message: NO_DOCTOR, specialties, note: 'A specialty suggestion is general guidance, not a diagnosis.' });
const hospitalStep = (over = {}) => ({ type: 'hospital_search', endpoint: '/api/hospitals/nearby', separate_component: true, ...over });
const SECTIONS = [
  { id: 'understanding', title: 'Understanding your symptoms', items: ['I understood that you mentioned: headache.'] },
  { id: 'information', title: 'Medical information', items: ['A headache is pain in the head. [1]'] },
  { id: 'risk_factors', title: 'Risk factors', items: ['Stress may raise the chance. [1]'] },
  { id: 'precautions', title: 'General precautions', items: ['Rest may help. [1]'] },
];
const symptomReply = () => ({
  ...fixture('api_assistant_symptom'),
  sections: SECTIONS,
  llm: GEMINI,
  answered: true,
  care: care([{ name: 'General medicine', directory_word: null, because: 'headache' }]),
  next_step: hospitalStep({ optional: true }),
});
const careReply = (over = {}) => ({
  ...fixture('api_assistant_hospital'),
  status: 'care_navigation',
  intent: 'doctor_availability',
  response: 'You asked about a Cardiology specialist.',
  care: care([{ name: 'Cardiology', directory_word: 'cardiology', because: null }]),
  next_step: hospitalStep({ specialty: { name: 'Cardiology', directory_word: 'cardiology' } }),
  ...over,
});
const health = (language_model) => () => ({ json: { ...fixture('health'), components: { ...fixture('health').components, language_model } } });

function setup(routes = {}) {
  window.location.hash = '#/assistant';
  setRegion('IN');
  const server = mockServer(routes);
  const user = userEvent.setup();
  const view = mountApp();
  return { server, user, ...view };
}
async function say(user, text) {
  await user.click(screen.getByLabelText('Your message'));
  await user.paste(text);
  await user.click(screen.getByRole('button', { name: 'Send' }));
}
const bubble = () => screen.getByRole('article', { name: 'Assistant reply' });
const finder = () => within(bubble()).getByRole('region', { name: 'Find hospitals near you' });

describe('an organised symptom answer', () => {
  it('shows the sections with citation links, the sources, the warning check and who wrote it', async () => {
    const { user } = setup({ [ASSISTANT]: () => ({ json: symptomReply() }) });
    await say(user, 'I have a mild headache');
    expect(await screen.findByRole('heading', { name: 'Health information' })).toBeInTheDocument();
    const titles = screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent.trim());
    const order = ['Health information', 'Symptoms and possible causes', 'Emergency assessment', 'Recommended next steps', 'Relevant doctors', 'Sources and references'];
    expect(titles.filter((t) => order.includes(t))).toEqual(order);
    for (const name of ['Risk factors', 'General precautions']) expect(screen.getByRole('heading', { name, level: 4 })).toBeInTheDocument();
    const info = screen.getByRole('region', { name: 'Health information' });
    expect(within(info).getByRole('link', { name: '[1]' })).toHaveAttribute('href', expect.stringMatching(/^https?:/));
    expect(within(screen.getByRole('region', { name: 'Emergency assessment' })).getByText(/not a complete medical safety assessment/)).toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'Sources' })).toBeInTheDocument();
    expect(screen.getByText(/Written by Google Gemini, from the sources above/)).toBeInTheDocument();
    expect(screen.queryByText(/gemini-3\.5-flash-lite/)).not.toBeInTheDocument(); // the model id is a developer detail
  });
  it('suggests a specialty, says doctor information is unavailable, and names no doctor or timing', async () => {
    const { user } = setup({ [ASSISTANT]: () => ({ json: symptomReply() }) });
    await say(user, 'I have a mild headache');
    const box = await screen.findByRole('region', { name: 'Relevant doctors' });
    expect(within(box).getByText('General medicine (for headache)')).toBeInTheDocument();
    expect(within(box).getByText(NO_DOCTOR)).toBeInTheDocument();
    expect(box.textContent).not.toMatch(/\bDr\.? [A-Z]|slot|\d(?::\d\d)? ?(am|pm)\b/);
    expect(within(box).queryByRole('button')).not.toBeInTheDocument();
  });
  it('offers the hospital search closed, and asks the browser for nothing', async () => {
    const geo = mockGeolocation();
    const { user, server } = setup({ [ASSISTANT]: () => ({ json: symptomReply() }) });
    await say(user, 'I have a mild headache');
    const summary = await screen.findByText(/Find hospitals near you/, { selector: 'summary' });
    expect(summary.closest('details')).not.toHaveAttribute('open');
    expect(geo).not.toHaveBeenCalled();
    expect(server.to(NEARBY)).toHaveLength(0);
  });
});

describe('the hospital search inside the chat', () => {
  it('searches only when pressed, by a typed place, and shows the cards', async () => {
    const reply = careReply({ intent: 'hospital_search', care: undefined, next_step: hospitalStep({ place: 'Koramangala' }) });
    const { user, server } = setup({ [ASSISTANT]: () => ({ json: reply }), [NEARBY]: () => ({ json: fixture('api_hospitals_nearby') }) });
    await say(user, 'Find hospitals near Koramangala');
    await waitFor(() => expect(finder()).toBeInTheDocument());
    expect(within(finder()).getByLabelText('Your location')).toHaveValue('Koramangala');
    expect(server.to(NEARBY)).toHaveLength(0);
    await user.click(within(finder()).getByRole('button', { name: 'Find hospitals' }));
    expect(await within(finder()).findByRole('region', { name: 'Nearby hospitals' })).toBeInTheDocument();
    expect(server.to(NEARBY)[0].body).toEqual({ location_text: 'Koramangala', radius_km: 10, limit: 5 });
    expect(within(finder()).getAllByRole('heading', { level: 3 }).length).toBeGreaterThan(1);
    expect(within(bubble()).getByRole('link', { name: /Find hospitals near me/ })).toHaveAttribute('href', '#/hospitals');
  });
  it('narrows by the asked specialty, and says so when records do not list it', async () => {
    const answers = [{ ...fixture('api_hospitals_nearby_empty') }, fixture('api_hospitals_nearby')];
    const geo = mockGeolocation();
    const { user, server } = setup({ [ASSISTANT]: () => ({ json: careReply() }), [NEARBY]: () => ({ json: answers.shift() }) });
    await say(user, 'Is a cardiologist available nearby?');
    expect(await screen.findByText(NO_DOCTOR)).toBeInTheDocument();
    await user.click(within(finder()).getByRole('button', { name: 'Find hospitals' }));
    expect(await within(finder()).findByText(/No hospital record nearby lists cardiology/)).toBeInTheDocument();
    expect(geo).toHaveBeenCalledTimes(1);
    expect(server.to(NEARBY).map((c) => c.body.specialty)).toEqual(['cardiology', undefined]);
  });
  it('explains a hospital search that fails, and keeps working', async () => {
    const reply = careReply({ care: undefined, next_step: hospitalStep({ place: 'Pune' }) });
    const { user } = setup({ [ASSISTANT]: () => ({ json: reply }), [NEARBY]: () => ({ status: 503, json: { success: false, error: { code: 'hospital_data_unavailable', message: 'The hospital data is not available right now.' } } }) });
    await say(user, 'Find hospitals near Pune');
    await waitFor(() => expect(finder()).toBeInTheDocument());
    await user.click(within(finder()).getByRole('button', { name: 'Find hospitals' }));
    expect(await within(finder()).findByText('The hospital data is not available right now.')).toBeInTheDocument();
    expect(screen.getByLabelText('Your message')).toBeEnabled();
  });
  it('after an emergency sits below the alert and uses the emergency list', async () => {
    const emergency = fixture('api_assistant_emergency');
    emergency.emergency_check.warning_signs = ['Chest pain or pressure'];
    const geo = mockGeolocation();
    const { user, server } = setup({
      [ASSISTANT]: () => ({ json: emergency }),
      'POST /api/emergency/assistance': () => ({ json: fixture('api_emergency_assistance') }),
      [EMERGENCY_NEARBY]: () => ({ json: fixture('api_emergency_nearby') }),
    });
    await say(user, 'I have severe chest pain');
    const alert = await screen.findByRole('alert');
    expect(within(alert).getByText('Warning sign found: Chest pain or pressure')).toBeInTheDocument();
    expect(within(alert).getByRole('link', { name: /Call 112/ })).toHaveAttribute('href', 'tel:112');
    expect(within(alert).queryByRole('button')).not.toBeInTheDocument();
    await waitFor(() => expect(server.to(EMERGENCY_NEARBY)).toHaveLength(1));
    expect(geo).toHaveBeenCalledTimes(1);
    expect(await within(finder()).findByRole('region', { name: 'Nearby hospitals' })).toBeInTheDocument();
    expect(server.to(EMERGENCY_NEARBY)).toHaveLength(1);
  });
});

describe('when Gemini is in use', () => {
  it('asks the person to leave out personal details, where they type', async () => {
    setup({ 'GET /api/health': health({ provider: 'gemini', model: 'gemini-3.5-flash-lite', configured: true, fallback: null }) });
    expect(await screen.findByText('Answers are written with Google Gemini. Leave out names, phone numbers and other personal details.')).toBeVisible();
  });
  it('says nothing of the sort with the local model', async () => {
    const { server } = setup();
    await waitFor(() => expect(server.to('GET /api/health')).toHaveLength(1));
    expect(screen.queryByText(/Answers are written with/)).not.toBeInTheDocument();
  });
  it('shows the reason when Gemini fails, with the source and no author', async () => {
    const message = 'The AI writing service is busy (rate limit), so no answer was written. Please try again in a minute. The closest source passage is shown instead.';
    const reply = { ...fixture('api_assistant_question'), llm: { ...GEMINI, status: 'rate_limited' }, answered: false, degraded: true, warnings: [{ code: 'llm_rate_limited', message }] };
    const { user } = setup({ [ASSISTANT]: () => ({ json: reply }) });
    await say(user, 'What are the symptoms of dengue?');
    expect(await screen.findByText(/busy \(rate limit\)/)).toBeInTheDocument();
    expect(screen.queryByText(/Written by/)).not.toBeInTheDocument();
  });
});

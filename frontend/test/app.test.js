import { screen, waitFor, within } from '@testing-library/dom';
import userEvent from '@testing-library/user-event';
import { fixture, mockGeolocation, mockServer, mountApp, setRegion } from './helpers.js';

// ---------------------------------------------------------------- helpers
const ASSISTANT = 'POST /api/assistant/message';
const ASSISTANCE = 'POST /api/emergency/assistance';
const NEARBY = 'POST /api/hospitals/nearby';
const reply = (name) => () => ({ json: fixture(name) });

function setup(routes = {}, region = 'IN', route = 'assistant') {
  window.location.hash = `#/${route}`;
  setRegion(region);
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
const developerView = () => window.history.replaceState(null, '', '/?debug=1');

// ---------------------------------------------------------------- the basics
describe('the page', () => {
  it('shows a welcome with examples, the disclaimer and the emergency numbers before anything is typed', () => {
    setup();
    expect(screen.getByRole('heading', { name: 'How can I help?' })).toBeInTheDocument();
    expect(screen.getByText(/not medical advice and not a diagnosis/)).toBeInTheDocument();
    const footer = within(screen.getByRole('contentinfo'));
    expect(footer.getByRole('link', { name: /112/ })).toHaveAttribute('href', 'tel:112');
    expect(footer.getByRole('link', { name: /108/ })).toHaveAttribute('href', 'tel:108');
    expect(screen.queryByRole('region', { name: 'Emergency numbers' })).not.toBeInTheDocument();
  });
  it('an example question is sent when clicked, with the message only (the server keeps its own region and safety rules)', async () => {
    const { user, server } = setup({ [ASSISTANT]: reply('api_assistant_question') });
    await user.click(screen.getByRole('button', { name: 'What are the symptoms of asthma?' }));
    expect(await screen.findByText(/Common symptoms of dengue include/)).toBeInTheDocument();
    expect(server.to(ASSISTANT)[0]?.body).toEqual({ message: 'What are the symptoms of asthma?' });
    expect(screen.queryByRole('heading', { name: 'How can I help?' })).not.toBeInTheDocument();
  });
  it('Enter sends, Shift+Enter makes a new line', async () => {
    const { user, server } = setup({ [ASSISTANT]: reply('api_assistant_greeting') });
    const box = screen.getByLabelText('Your message');
    await user.type(box, 'line one{Shift>}{Enter}{/Shift}line two');
    expect(box).toHaveValue('line one\nline two');
    expect(server.to(ASSISTANT)).toHaveLength(0);
    await user.type(box, '{Enter}');
    await waitFor(() => expect(server.to(ASSISTANT)).toHaveLength(1));
    expect(server.to(ASSISTANT)[0]?.body.message).toBe('line one\nline two');
    expect(box).toHaveValue('');
  });
  it('will not send an empty message', () => {
    const { server } = setup();
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled();
    expect(server.to(ASSISTANT)).toHaveLength(0);
  });
});

// ---------------------------------------------------------------- answers
describe('an answer from the knowledge base', () => {
  it('shows the text, the category, the sources with their dates and licences, and the disclaimer once', async () => {
    const data = fixture('api_assistant_question');
    const { user } = setup({ [ASSISTANT]: reply('api_assistant_question') });
    await say(user, 'What are the common symptoms of dengue?');
    await screen.findByText(/Common symptoms of dengue include/);
    expect(within(bubble()).getByText('General medical information')).toBeInTheDocument();
    const sources = screen.getByRole('region', { name: 'Sources' });
    const links = within(sources).getAllByRole('link');
    expect(links[0]).toHaveAttribute('href', new URL(data.sources[0].url).href);
    expect(links[0]).toHaveAttribute('target', '_blank');
    expect(links[0]).toHaveAttribute('rel', expect.stringContaining('noopener'));
    expect(within(sources).getAllByText(/Last updated 2025-08-21; published 2025-08-21; collected 2026-11-18/).length).toBeGreaterThan(0); // the date the server recorded
    expect(within(sources).getByText(/over 5 years old: check whether guidance has changed/i)).toBeInTheDocument();
    expect(within(sources).getAllByText(/Licence:/).length).toBe(data.sources.length);
    expect(screen.queryByText(/^Sources:/)).not.toBeInTheDocument(); // the server's plain-text list is not shown twice
    expect(screen.getAllByText(/This is general educational information/)).toHaveLength(1);
    expect(screen.getByText(/Built from the 3 sources above/)).toBeInTheDocument();
    expect(screen.getByLabelText('Your message')).toHaveValue('');
  });
  it('looks like a conversation: avatars, a time under each message, a round-cornered send button', async () => {
    const { user, container } = setup({ [ASSISTANT]: reply('api_assistant_question') });
    expect(screen.getByLabelText('Your message')).toHaveAttribute('placeholder', 'Type your symptoms or question…');
    await say(user, 'What are the common symptoms of dengue?');
    await screen.findByText(/Common symptoms of dengue include/);
    const you = screen.getByRole('article', { name: 'You said' });
    for (const article of [you, bubble()]) {
      const time = article.querySelector('time.stamp');
      expect(time).not.toBeNull();
      expect(time.textContent).toMatch(/^\d{1,2}:\d{2}\s?(AM|PM)?$/i);
    }
    expect(you.querySelector('.avatar.user')).not.toBeNull();
    expect(screen.getByRole('button', { name: 'Send' })).toHaveClass('send-round');
    expect(container.querySelector('.chat-logo')).not.toBeNull();
  });
  it('citation markers in the text link to their source', async () => {
    const data = fixture('api_assistant_question');
    const { user, container } = setup({ [ASSISTANT]: reply('api_assistant_question') });
    await say(user, 'dengue');
    await screen.findByText(/Common symptoms of dengue include/);
    expect(container.querySelector('sup.cite a')).toHaveAttribute('href', new URL(data.sources[0].url).href);
  });
  it('an answer that arrives with no sources is flagged as unverified, never as source-backed', async () => {
    const data = { ...fixture('api_assistant_question'), sources: [] };
    const { user } = setup({ [ASSISTANT]: () => ({ json: data }) });
    await say(user, 'dengue');
    expect(await screen.findByText('No sources came with this answer')).toBeInTheDocument();
    expect(screen.queryByText(/Built from the/)).not.toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Sources' })).not.toBeInTheDocument();
  });
  it('"no relevant source" is shown as the server worded it, with no sources section and no invented citation', async () => {
    const data = {
      ...fixture('api_assistant_question'),
      status: 'no_support',
      answered: false,
      sources: [],
      response: 'The medical knowledge base I have could not support an answer to this question, so I would rather not guess.',
    };
    const { user, container } = setup({ [ASSISTANT]: () => ({ json: data }) });
    await say(user, 'treatment for flarnaxia');
    expect(await screen.findByText(/could not support an answer/)).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Sources' })).not.toBeInTheDocument();
    expect(container.querySelector('sup.cite')).toBeNull();
    expect(screen.queryByText('No sources came with this answer')).not.toBeInTheDocument(); // it did not claim to be an answer
  });
  it('says plainly when the AI model was not available and the text is taken from the sources', async () => {
    const data = { ...fixture('api_assistant_question'), status: 'degraded_llm_unavailable', degraded: true, components: { emergency: 'used', nlp: 'used', ml: 'skipped', rag: 'llm_unavailable', llm: 'unavailable' } };
    developerView();
    const { user } = setup({ [ASSISTANT]: () => ({ json: data }) });
    await say(user, 'dengue');
    await screen.findByText(/Common symptoms of dengue include/);
    expect(within(bubble()).getByText('Reduced mode')).toBeInTheDocument();
    await user.click(within(bubble()).getByText('How this reply was made'));
    expect(within(bubble()).getByText(/AI model: unavailable/)).toBeInTheDocument();
  });
  it('a dose request is shown as a refusal, not as an answer', async () => {
    const { user } = setup({ [ASSISTANT]: reply('api_assistant_dose_refusal') });
    await say(user, 'How much paracetamol can I give my two-year-old child?');
    expect(await within(bubble()).findByText('Not answered for safety reasons')).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Sources' })).not.toBeInTheDocument();
  });
  it('small talk is labelled as general conversation', async () => {
    const { user } = setup({ [ASSISTANT]: reply('api_assistant_greeting') });
    await say(user, 'hello');
    expect(await within(bubble()).findByText('General conversation')).toBeInTheDocument();
  });
  it('a hospital question gets guidance and links to the searches, and the assistant names no hospital', async () => {
    const { user } = setup({ [ASSISTANT]: reply('api_assistant_hospital') });
    await say(user, 'find hospitals near me');
    expect(await within(bubble()).findByText('Hospital search guidance')).toBeInTheDocument();
    expect(within(bubble()).getByRole('link', { name: /Find hospitals near me/ })).toHaveAttribute('href', '#/hospitals');
    expect(within(bubble()).queryByRole('link', { name: /Compare hospitals/ })).not.toBeInTheDocument();
  });
  it('an appointment request is declined in words, and no booking control appears', async () => {
    const { user } = setup({ [ASSISTANT]: reply('api_assistant_appointment') });
    await say(user, 'I want to book an appointment');
    expect(await screen.findByText(/not something this application can do/)).toBeInTheDocument();
    expect(within(bubble()).queryByRole('button', { name: /book|reserve|confirm/i })).not.toBeInTheDocument();
    expect(within(bubble()).queryByRole('link', { name: /book|reserve|confirm/i })).not.toBeInTheDocument();
  });
});

describe('a symptom report', () => {
  it('keeps technical details out of the ordinary view', async () => {
    const { user } = setup({ [ASSISTANT]: reply('api_assistant_symptom') });
    await say(user, 'I have a headache and fever since yesterday');
    await within(bubble()).findByText('Symptom-related information');
    expect(screen.queryByRole('region', { name: 'Experimental symptom category' })).not.toBeInTheDocument();
    expect(screen.queryByText('How this reply was made')).not.toBeInTheDocument();
    for (const name of ['Symptoms and possible causes', 'Emergency assessment']) expect(within(bubble()).getByRole('heading', { name })).toBeInTheDocument();
  });
  it('shows what the language step understood, and says plainly that the experimental model gave no category', async () => {
    developerView();
    const { user } = setup({ [ASSISTANT]: reply('api_assistant_symptom') });
    await say(user, 'I have a headache and fever since yesterday');
    expect(await within(bubble()).findByText('Symptom-related information')).toBeInTheDocument();
    const understood = within(bubble()).getByRole('region', { name: 'What I understood' });
    expect(within(understood).getByText('headache, fever')).toBeInTheDocument();
    expect(within(understood).getByText('since yesterday')).toBeInTheDocument();
    const ml = within(bubble()).getByRole('region', { name: 'Experimental symptom category' });
    expect(within(ml).getByText('Experimental')).toBeInTheDocument();
    expect(within(ml).getByText('No symptom category was given')).toBeInTheDocument();
    expect(within(ml).getByText(/not a diagnosis/)).toBeInTheDocument();
    expect(within(ml).getByText(/not confident enough/)).toBeInTheDocument();
  });
  it('a symptom category is shown as a category: experimental, not a disease, no percentage', async () => {
    const data = fixture('api_assistant_symptom');
    developerView();
    data.ml_classification = { status: 'used', used: true, category: 'respiratory_symptoms', abstained: false, reason: null, experimental: true, model: 'linear_svm' };
    const { user } = setup({ [ASSISTANT]: () => ({ json: data }) });
    await say(user, 'a cough');
    const ml = await screen.findByRole('region', { name: 'Experimental symptom category' });
    expect(within(ml).getByText('Symptom category: respiratory symptoms')).toBeInTheDocument();
    expect(within(ml).getByText('Experimental')).toBeInTheDocument();
    expect(within(ml).getByText(/not a diagnosis and not a disease name/)).toBeInTheDocument();
    expect(ml.textContent).not.toMatch(/%|\d\.\d|confidence|probab/i);
  });
  it('never shows a disease name as a possible match', async () => {
    const { user } = setup({ [ASSISTANT]: reply('api_assistant_symptom') });
    await say(user, 'I have a headache and fever since yesterday');
    await within(bubble()).findByText('Symptom-related information');
    expect(screen.queryByText(/possible matches/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/typhoid|dengue|malaria/i)).not.toBeInTheDocument();
  });
  it('a model that could not run says so and still shows the reply', async () => {
    const data = fixture('api_assistant_symptom');
    developerView();
    data.ml_classification = { status: 'unavailable', used: false, category: null, abstained: true, reason: 'model_unavailable', experimental: true };
    const { user } = setup({ [ASSISTANT]: () => ({ json: data }) });
    await say(user, 'headache');
    expect(await screen.findByText(/model files were not available/)).toBeInTheDocument();
  });
});

// ---------------------------------------------------------------- emergencies: the server decides, the page shows it
describe('an emergency reply', () => {
  const emergencyRoutes = (over = {}) => ({ [ASSISTANT]: reply('api_assistant_emergency'), [ASSISTANCE]: reply('api_emergency_assistance'), ...over });

  it('is shown prominently, first, with tap-to-call buttons built from the verified contacts', async () => {
    const { user } = setup(emergencyRoutes());
    await say(user, 'I have severe chest pain right now');
    const alert = await screen.findByText('This may be an emergency');
    const panel = alert.closest('[role="alert"]');
    expect(panel).toHaveClass('danger');
    expect(bubble().querySelector('.bubble').firstElementChild).toBe(panel); // before everything else in the reply
    expect(within(panel).getByRole('link', { name: /Call 112/ })).toHaveAttribute('href', 'tel:112');
    expect(within(panel).getByRole('link', { name: /Call 108/ })).toHaveAttribute('href', 'tel:108');
    expect(within(panel).getByText('Emergency guidance')).toBeInTheDocument();
  });
  it('shows where the numbers come from, when they were verified, and their limits', async () => {
    const { user } = setup(emergencyRoutes());
    await say(user, 'I have severe chest pain right now');
    const panel = (await screen.findByText('This may be an emergency')).closest('[role="alert"]');
    expect(within(panel).getAllByText(/Verified from official pages on 2026-11-19/).length).toBe(2);
    const official = within(panel).getAllByRole('link').filter((a) => /pib\.gov\.in|dial112\.mppolice\.gov\.in/.test(a.getAttribute('href') ?? ''));
    expect(official.length).toBeGreaterThanOrEqual(3); // the official pages the server lists for the two numbers
    for (const a of official) expect(a).toHaveAttribute('target', '_blank');
    expect(within(panel).getByText(/108 is an ambulance number that exists in many states but not all/)).toBeInTheDocument();
  });
  it('keeps the call buttons and the instruction to call yourself, with none of the ambulance statements and no booking, tracking or dispatch control', async () => {
    const { user } = setup(emergencyRoutes());
    await say(user, 'I have severe chest pain right now');
    const panel = (await screen.findByText('This may be an emergency')).closest('[role="alert"]');
    expect(within(panel).getByText(/You must make the call yourself: tapping a number only opens your phone/)).toBeInTheDocument();
    for (const line of [/Ambulance dispatch is not connected/, /Ambulance booking is not supported/, /Ambulance tracking is not supported/, /cannot contact emergency services/, /depends on where you are/]) {
      expect(panel.textContent, String(line)).not.toMatch(line);
    }
    expect(within(panel).queryByRole('button')).not.toBeInTheDocument();
    expect(within(panel).queryByRole('link', { name: /book|track|dispatch|send an ambulance|request an ambulance/i })).not.toBeInTheDocument();
  });
  it('adds the emergency-assistance instructions once the server has flagged it, and sends the same message', async () => {
    const { user, server } = setup(emergencyRoutes());
    await say(user, 'I have severe chest pain right now');
    expect(await screen.findByText(/Tell the operator where you are/)).toBeInTheDocument();
    expect(server.to(ASSISTANCE)).toHaveLength(1);
    expect(server.to(ASSISTANCE)[0]?.body).toEqual({ message: 'I have severe chest pain right now' });
  });
  it('still shows the numbers if the extra instructions cannot be loaded', async () => {
    const { user } = setup(emergencyRoutes({ [ASSISTANCE]: () => ({ status: 500, json: { error: { message: 'x' } } }) }));
    await say(user, 'I have severe chest pain right now');
    const panel = (await screen.findByText('This may be an emergency')).closest('[role="alert"]');
    await waitFor(() => expect(within(panel).getByRole('link', { name: /Call 112/ })).toBeInTheDocument());
    expect(screen.queryByText(/Tell the operator where you are/)).not.toBeInTheDocument();
  });
  it('asks the browser for the location once and lists the nearest hospitals below the alert', async () => {
    const geo = mockGeolocation();
    const { user, server } = setup(emergencyRoutes({ 'POST /api/emergency/nearby-hospitals': reply('api_emergency_nearby') }));
    await say(user, 'I have severe chest pain right now');
    const panel = (await screen.findByText('This may be an emergency')).closest('[role="alert"]');
    expect(within(panel).getByRole('link', { name: /Emergency page/ })).toHaveAttribute('href', '#/emergency');
    expect(await within(bubble()).findByRole('region', { name: 'Nearby hospitals' })).toBeInTheDocument();
    expect(geo).toHaveBeenCalledTimes(1);
    expect(server.to('POST /api/emergency/nearby-hospitals')).toHaveLength(1);
    expect(server.to(NEARBY)).toHaveLength(0);
  });
  it('if the location is refused, says so and still lets the person type a place', async () => {
    mockGeolocation({ error: 1 });
    const { user, server } = setup(emergencyRoutes());
    await say(user, 'I have severe chest pain right now');
    expect(await screen.findByText(/Location access is blocked/)).toBeInTheDocument();
    expect(within(bubble()).getByRole('button', { name: 'Find hospitals' })).toBeEnabled();
    expect(server.to('POST /api/emergency/nearby-hospitals')).toHaveLength(0);
  });
  it('after a self-harm message asks for nothing until the person presses the button', async () => {
    const data = fixture('api_assistant_emergency');
    data.emergency_check.crisis = true;
    const geo = mockGeolocation();
    const { user } = setup(emergencyRoutes({ [ASSISTANT]: () => ({ json: data }) }));
    await say(user, 'I want to end my life');
    await screen.findByText('This may be an emergency');
    expect(geo).not.toHaveBeenCalled();
    expect(within(bubble()).getByRole('button', { name: 'Find hospitals' })).toBeInTheDocument();
  });
  it('does not call anyone: nothing navigates to a tel: link by itself', async () => {
    const { user } = setup(emergencyRoutes());
    const before = window.location.href;
    await say(user, 'I have severe chest pain right now');
    await screen.findByText('This may be an emergency');
    expect(window.location.href).toBe(before);
  });
  it('is NOT decided by the page: if the server says nothing was found, no emergency panel is shown, whatever was typed', async () => {
    const { user, server } = setup({ [ASSISTANT]: reply('api_assistant_greeting'), [ASSISTANCE]: reply('api_emergency_assistance') });
    await say(user, 'I have severe chest pain right now');
    await within(bubble()).findByText('General conversation');
    expect(screen.queryByText('This may be an emergency')).not.toBeInTheDocument();
    expect(server.to(ASSISTANCE)).toHaveLength(0);
  });
  it('a request for more detail keeps the call buttons and does not ask the assistance service', async () => {
    const data = fixture('api_assistant_emergency');
    Object.assign(data, { status: 'emergency_clarification', emergency_detected: false, risk_level: 'needs_clarification', requires_clarification: true, clarification_question: 'Is the pain happening right now?' });
    const { user, server } = setup({ [ASSISTANT]: () => ({ json: data }), [ASSISTANCE]: reply('api_emergency_assistance') });
    await say(user, 'chest pain');
    const title = await screen.findByText('Is someone in danger right now?');
    expect(within(title.closest('[role="alert"]')).getByRole('link', { name: /Call 112/ })).toBeInTheDocument();
    expect(server.to(ASSISTANCE)).toHaveLength(0);
  });
  it('when the emergency check cannot run, says the message was NOT checked, gives the numbers, and never reads as an all-clear', async () => {
    const body = {
      success: false,
      status: 'emergency_check_unavailable',
      response:
        'The emergency check could not run, so your message was NOT checked and I will not answer it as if it had been. If this could be an emergency, call your local emergency number now (in India, 112 is the national emergency number).',
      risk_level: 'unchecked',
      emergency_detected: false,
      emergency_check_failed: true,
      emergency_check: { emergency_contacts: [] },
      components: { emergency: 'failed', nlp: 'skipped', ml: 'skipped', rag: 'skipped', llm: 'skipped' },
      session_id: 's_x',
    };
    const { user, server } = setup({ [ASSISTANT]: () => ({ status: 503, json: body }), [ASSISTANCE]: reply('api_emergency_assistance') });
    await say(user, 'I have severe chest pain right now');
    const title = await screen.findByText('Your message could not be checked for emergency signs');
    const panel = title.closest('[role="alert"]');
    expect(within(panel).getByText(/not an all-clear/)).toBeInTheDocument();
    expect(within(panel).getByText(/was NOT checked/)).toBeInTheDocument();
    expect(within(panel).getByRole('link', { name: /Call 112/ })).toHaveAttribute('href', 'tel:112'); // the page's own list for the region
    expect(bubble().textContent).not.toMatch(/you are safe|no emergency|nothing to worry|everything is fine|looks fine/i);
    expect(screen.queryByText('General conversation')).not.toBeInTheDocument();
    expect(server.to(ASSISTANCE)).toHaveLength(0);
  });
});

// ---------------------------------------------------------------- the conversation thread
describe('keeping the thread', () => {
  it('sends the session id the server gave, and starts over after "New chat"', async () => {
    const first = { ...fixture('api_assistant_greeting'), session_id: 's_first' };
    const { user, server } = setup({ [ASSISTANT]: () => ({ json: first }) });
    await say(user, 'hello');
    await screen.findByText('General conversation');
    await say(user, 'hello again');
    await waitFor(() => expect(server.to(ASSISTANT)).toHaveLength(2));
    expect(server.to(ASSISTANT)[0]?.body).toEqual({ message: 'hello' });
    expect(server.to(ASSISTANT)[1]?.body).toEqual({ message: 'hello again', session_id: 's_first' });
    await user.click(screen.getByRole('button', { name: /New chat/ }));
    await say(user, 'hello a third time');
    await waitFor(() => expect(server.to(ASSISTANT)).toHaveLength(3));
    expect(server.to(ASSISTANT)[2]?.body).toEqual({ message: 'hello a third time' });
  });
  it('the conversation is not stored in the browser: only the region choice is, and nothing is put in a URL', async () => {
    const data = { ...fixture('api_assistant_emergency'), session_id: 's_secret_session' };
    const { user, server } = setup({ [ASSISTANT]: () => ({ json: data }), [ASSISTANCE]: reply('api_emergency_assistance') });
    await say(user, 'zebra-quartz-77 crushing chest pain');
    await screen.findByText('This may be an emergency');
    expect(Object.keys(localStorage)).toEqual(['healthcare-assistant.region']);
    expect(localStorage.length + sessionStorage.length).toBe(1);
    expect(JSON.stringify({ ...localStorage })).not.toMatch(/zebra|s_secret/);
    for (const c of server.calls) {
      expect(c.url).toBe(c.path);
      expect(c.url).not.toMatch(/[?#]|zebra/);
    }
    expect(document.cookie).toBe('');
  });
});

// ---------------------------------------------------------------- when things go wrong
describe('errors', () => {
  it('too many requests: says how long to wait, and still puts the emergency numbers in front of the person', async () => {
    const { user } = setup({ [ASSISTANT]: () => ({ status: 429, headers: { 'Retry-After': '7' }, json: { error: { code: 'rate_limited', message: 'x' } } }) });
    await say(user, 'hello');
    const alert = await screen.findByRole('alert');
    expect(within(alert).getByText(/wait 7 seconds/)).toBeInTheDocument();
    expect(within(alert).getByRole('link', { name: /Call 112/ })).toHaveAttribute('href', 'tel:112');
  });
  it('server unreachable: says so, puts the emergency numbers right there, and "Try again" works once it is back', async () => {
    let up = false;
    const { user, server } = setup({ [ASSISTANT]: () => (up ? { json: fixture('api_assistant_question') } : { networkError: true }) });
    await say(user, 'What are the common symptoms of dengue?');
    const alert = await screen.findByRole('alert');
    expect(within(alert).getByText("Can't reach the assistant")).toBeInTheDocument();
    expect(within(alert).getByRole('link', { name: /Call 112/ })).toHaveAttribute('href', 'tel:112');
    await waitFor(() => expect(server.to('GET /api/health').length).toBeGreaterThanOrEqual(2));
    up = true;
    await user.click(within(alert).getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText(/Common symptoms of dengue include/)).toBeInTheDocument();
    expect(screen.queryByText("Can't reach the assistant")).not.toBeInTheDocument();
    expect(server.to(ASSISTANT)).toHaveLength(2);
    expect(server.to(ASSISTANT)[1]?.body.message).toBe('What are the common symptoms of dengue?'); // the same message, not retyped
  });
  it('a server error is explained without technical details', async () => {
    const { user } = setup({ [ASSISTANT]: () => ({ status: 500, json: { error: { code: 'internal_error', message: 'Traceback (most recent call last): secret' } } }) });
    await say(user, 'hello');
    const alert = await screen.findByRole('alert');
    expect(within(alert).getByText('Something went wrong on our side')).toBeInTheDocument();
    expect(alert).not.toHaveTextContent('Traceback');
    expect(within(alert).getByRole('link', { name: /Call 112/ })).toBeInTheDocument();
  });
  it('a refused message (422) is explained and not offered for a pointless retry', async () => {
    const { user } = setup({ [ASSISTANT]: () => ({ status: 422, json: fixture('api_assistant_rejected') }) });
    await say(user, 'hello');
    const alert = await screen.findByRole('alert');
    expect(within(alert).getByText("That couldn't be sent")).toBeInTheDocument();
    expect(within(alert).queryByRole('button', { name: 'Try again' })).not.toBeInTheDocument();
  });
  it('"Stop" cancels the wait, and says so', async () => {
    const { user } = setup({ [ASSISTANT]: () => ({ hang: true }) });
    await say(user, 'What causes glaucoma?');
    expect(await screen.findByText('Working on your message…')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Stop' }));
    const alert = await screen.findByRole('alert');
    expect(within(alert).getByText('Stopped')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Send' })).toBeInTheDocument();
  });
  it('"New chat" clears everything, and an answer that arrives afterwards is thrown away', async () => {
    let release = () => undefined;
    const gate = new Promise((resolve) => (release = resolve));
    const { user } = setup({
      [ASSISTANT]: async () => {
        await gate;
        return { json: fixture('api_assistant_question') };
      },
    });
    await say(user, 'What causes glaucoma?');
    await screen.findByText('Working on your message…');
    await user.click(screen.getByRole('button', { name: /New chat/ }));
    expect(screen.getByRole('heading', { name: 'How can I help?' })).toBeInTheDocument();
    release();
    await new Promise((r) => setTimeout(r, 50));
    expect(screen.queryByText(/Common symptoms of dengue include/)).not.toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'How can I help?' })).toBeInTheDocument();
  });
  it('only one question is in flight at a time', async () => {
    const { user, server } = setup({ [ASSISTANT]: () => ({ hang: true }) });
    await say(user, 'first');
    await screen.findByRole('button', { name: 'Stop' });
    expect(screen.queryByRole('button', { name: 'Send' })).not.toBeInTheDocument();
    await user.type(screen.getByLabelText('Your message'), 'second{Enter}');
    expect(server.to(ASSISTANT)).toHaveLength(1);
  });
});

// ---------------------------------------------------------------- limits
describe('message length', () => {
  it('uses the limit the server reports, and blocks sending over it', async () => {
    const health = { ...fixture('health'), limits: { max_message_chars: 30 } };
    const { user, server } = setup({ 'GET /api/health': () => ({ json: health }) });
    await waitFor(() => expect(server.to('GET /api/health')).toHaveLength(1));
    await user.click(screen.getByLabelText('Your message'));
    await user.paste('x'.repeat(31));
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled();
    expect(await screen.findByText(/1 character too many/)).toBeInTheDocument();
    await user.keyboard('{Backspace}');
    expect(screen.getByRole('button', { name: 'Send' })).toBeEnabled();
  });
});

// ---------------------------------------------------------------- server status
describe('server status', () => {
  it('server not reachable', async () => {
    setup({ 'GET /api/health': () => ({ networkError: true }) });
    const banner = await screen.findByText(/Can't reach the assistant server/);
    expect(banner.closest('[role="status"]')).toHaveTextContent('112 (national emergency) or 108 (ambulance)');
  });
  it('models still loading', async () => {
    setup({ 'GET /api/health': () => ({ json: { ...fixture('health'), ready: false } }) });
    expect(await screen.findByText(/Starting up\./)).toBeInTheDocument();
  });
  it('AI model not running: says answers will come straight from sources, and that emergency detection still works', async () => {
    const health = fixture('health');
    health.status = 'degraded';
    health.components.language_model = { ...health.components.language_model, reachable: false };
    setup({ 'GET /api/health': () => ({ json: health }) });
    expect(await screen.findByText(/The AI model is not running/)).toBeInTheDocument();
    expect(screen.getByText('Emergency detection still works.')).toBeInTheDocument();
  });
  it('a failed start-up is reported, not shown as "starting up" for ever', async () => {
    setup({ 'GET /api/health': () => ({ json: { ...fixture('health'), ready: false, status: 'degraded', warmup_error: 'OSError' } }) });
    expect(await screen.findByText(/problem while starting up/)).toBeInTheDocument();
    expect(screen.queryByText(/Starting up\./)).not.toBeInTheDocument();
  });
  it('nothing is shown when all is well', async () => {
    const { server } = setup();
    await waitFor(() => expect(server.to('GET /api/health')).toHaveLength(1));
    expect(screen.queryByText(/Starting up/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Can't reach/)).not.toBeInTheDocument();
    expect(screen.queryByText(/not running/)).not.toBeInTheDocument();
  });
});

// ---------------------------------------------------------------- region
describe('region', () => {
  it('changing it changes the emergency numbers in the footer and is remembered', async () => {
    const { user } = setup({}, 'IN');
    const bar = () => within(screen.getByRole('contentinfo'));
    expect(bar().getByRole('link', { name: /108/ })).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText('Region'), 'US');
    expect(bar().getByRole('link', { name: /911/ })).toHaveAttribute('href', 'tel:911');
    expect(bar().queryByRole('link', { name: /108/ })).not.toBeInTheDocument();
    expect(screen.getByLabelText('Region')).toHaveValue('US');
    expect(localStorage.getItem('healthcare-assistant.region')).toBe('US');
  });
  it('is not sent to the assistant: the server decides which verified numbers it shows', async () => {
    const { user, server } = setup({ [ASSISTANT]: reply('api_assistant_greeting') }, 'GB');
    await say(user, 'hello');
    await waitFor(() => expect(server.to(ASSISTANT)).toHaveLength(1));
    expect(server.to(ASSISTANT)[0]?.body).not.toHaveProperty('region');
  });
});

// ---------------------------------------------------------------- the live "other places" panel (pharmacies, clinics, labs)
describe('Find care nearby (live map lookup, other kinds of places)', () => {
  const panel = () => screen.getByRole('region', { name: 'Find care nearby' });
  const open = (routes = {}) => {
    const view = setup(routes, 'IN', 'hospitals');
    document.querySelector('details.more-tools').open = true;
    return view;
  };
  it('searches with the device position for the chosen kind of place', async () => {
    const geo = mockGeolocation();
    const { user, server } = open({ [NEARBY]: reply('nearby_pharmacy_place') });
    await user.selectOptions(within(panel()).getByLabelText('What are you looking for?'), 'pharmacy');
    await user.click(within(panel()).getByRole('button', { name: 'Use my location' }));
    expect(await within(panel()).findByRole('region', { name: 'Nearest pharmacies' })).toBeInTheDocument();
    expect(geo.mock.calls[0]?.[2]).toMatchObject({ timeout: 10_000 });
    expect(server.to(NEARBY)[0]?.body).toEqual({ location: { lat: 12.9716, lon: 77.5946 }, kind: 'pharmacy', limit: 5, emergency: false, region: 'IN' });
  });
  it('"emergency department first" is only for hospitals, and is sent as emergency mode', async () => {
    mockGeolocation();
    const { user, server } = open({ [NEARBY]: reply('nearby_hospitals') });
    await user.click(within(panel()).getByRole('checkbox', { name: /emergency department first/ }));
    await user.click(within(panel()).getByRole('button', { name: 'Use my location' }));
    await within(panel()).findByRole('region', { name: 'Nearest hospitals' });
    expect(server.to(NEARBY)[0]?.body.emergency).toBe(true);
    await user.selectOptions(within(panel()).getByLabelText('What are you looking for?'), 'dentist');
    expect(within(panel()).queryByRole('checkbox')).not.toBeInTheDocument();
  });
  it('searches by a typed area or PIN code, without asking the browser', async () => {
    const geo = mockGeolocation();
    const { user, server } = open({ [NEARBY]: reply('nearby_pharmacy_place') });
    const search = within(panel()).getByRole('button', { name: 'Search this area' });
    expect(search).toBeDisabled();
    await user.type(within(panel()).getByLabelText('Type an area or PIN code'), '560034');
    await user.click(search);
    await within(panel()).findByRole('region');
    expect(server.to(NEARBY)[0]?.body).toEqual({ place: '560034', kind: 'hospital', limit: 5, emergency: false, region: 'IN' });
    expect(geo).not.toHaveBeenCalled();
  });
  it('says clearly when the place is not found', async () => {
    const { user } = open({ [NEARBY]: () => ({ json: { ...fixture('nearby_hospitals'), ok: false, error: 'place_not_found', facilities: [] } }) });
    await user.type(within(panel()).getByLabelText('Type an area or PIN code'), 'Zzzzzz');
    await user.click(within(panel()).getByRole('button', { name: 'Search this area' }));
    expect(await within(panel()).findByText(/couldn't find that place/)).toBeInTheDocument();
    expect(within(panel()).queryByRole('button', { name: 'Try again' })).not.toBeInTheDocument();
  });
  it('a second search replaces the first', async () => {
    mockGeolocation();
    let n = 0;
    const { user } = open({ [NEARBY]: () => ({ json: fixture(++n === 1 ? 'nearby_hospitals' : 'nearby_pharmacy_place') }) });
    await user.click(within(panel()).getByRole('button', { name: 'Use my location' }));
    await within(panel()).findByRole('region', { name: 'Nearest hospitals' });
    await user.selectOptions(within(panel()).getByLabelText('What are you looking for?'), 'pharmacy');
    await user.click(within(panel()).getByRole('button', { name: 'Use my location' }));
    await within(panel()).findByRole('region', { name: 'Nearest pharmacies' });
    expect(within(panel()).queryByRole('region', { name: 'Nearest hospitals' })).not.toBeInTheDocument();
  });
});

// ---------------------------------------------------------------- hostile data
describe('hostile data from a reply is shown as text, never run', () => {
  it('reply text, source fields and contact numbers cannot inject markup or javascript: links', async () => {
    const data = fixture('api_assistant_question');
    data.response = 'Be careful <img src=z onerror=alert(8)> [1]\n\nSources:\n[1] t, s: javascript:alert(9)';
    data.sources = [{ n: 1, title: '<i>Source</i>', organization: '<b>org</b>', url: 'javascript:alert(6)', cited_text: '<img src=y onerror=alert(7)>', collected_date: '2026-11-18', license: '<u>x</u>' }];
    data.emergency_check.emergency_contacts = [{ number: 'javascript:alert(1)', label: 'bad' }, { number: '112', label: 'National emergency number', official_source_urls: ['javascript:alert(2)'] }];
    const { user, container } = setup({ [ASSISTANT]: () => ({ json: data }) });
    await say(user, 'hello');
    await screen.findByText(/Be careful <img src=z onerror=alert\(8\)>/);
    expect(screen.getByRole('main').querySelector('img, script, i, b, u')).toBeNull();
    for (const a of container.querySelectorAll('a')) expect(a.getAttribute('href') ?? '').not.toMatch(/^\s*javascript:/i);
    expect(screen.getByText('<i>Source</i>')).toBeInTheDocument();
    expect(screen.getByText('<b>org</b>', { exact: false })).toBeInTheDocument();
  });
  it('a contact number from the server that is not plain digits never becomes a call link', async () => {
    const data = fixture('api_assistant_emergency');
    data.emergency_check.emergency_contacts = [{ number: 'javascript:alert(1)', label: 'bad', short_label: 'bad' }];
    const { user } = setup({ [ASSISTANT]: () => ({ json: data }), [ASSISTANCE]: () => ({ status: 500, json: {} }) });
    await say(user, 'chest pain');
    const panel = (await screen.findByText('This may be an emergency')).closest('[role="alert"]');
    for (const a of panel.querySelectorAll('a')) expect(a.getAttribute('href')).not.toMatch(/javascript/i);
    expect(within(panel).getByRole('link', { name: /Call 112/ })).toHaveAttribute('href', 'tel:112'); // the page's own list for the region is used instead
  });
});

describe('accessibility basics', () => {
  it('has one main landmark, a skip link, a labelled conversation and labelled form controls', () => {
    setup();
    expect(screen.getAllByRole('main')).toHaveLength(1);
    expect(screen.getByRole('link', { name: 'Skip to main content' })).toBeInTheDocument();
    expect(screen.getByRole('log', { name: 'Conversation' })).toBeInTheDocument();
    expect(screen.getByLabelText('Your message')).toHaveAttribute('id', 'composer');
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1);
  });
});

// What the page shows when the server writes answers with the Claude API (the server adds an `llm` field to such replies).
import { screen, waitFor } from '@testing-library/dom';
import userEvent from '@testing-library/user-event';
import { fixture, mockServer, mountApp, setRegion } from './helpers.js';

const ASSISTANT = 'POST /api/assistant/message';
const CLAUDE = { provider: 'anthropic', model: 'claude-opus-5-5', status: 'ok', fallback_from: null, fallback_reason: null, cached: false };
const answer = (over = {}) => () => ({ json: { ...fixture('api_assistant_question'), ...over } });
const health = (language_model, status = 'ok') => () => ({ json: { ...fixture('health'), status, components: { ...fixture('health').components, language_model } } });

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

describe('an answer written by Claude', () => {
  it('names the model and still shows the sources; the request carries only the message', async () => {
    const { user, server } = setup({ [ASSISTANT]: answer({ llm: CLAUDE }) });
    await say(user, 'What are the symptoms of asthma?');
    expect(await screen.findByText(/Written by Claude, from the sources above\. An AI model can make mistakes\./)).toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'Sources' })).toBeInTheDocument();
    expect(server.to(ASSISTANT)[0].body).toEqual({ message: 'What are the symptoms of asthma?' });
    expect(JSON.stringify(server.calls.map((c) => [c.url, c.init.headers, c.body]))).not.toMatch(/api[_-]?key|anthropic|authorization/i);
  });
  it('a follow-up goes to the same conversation', async () => {
    const { user, server } = setup({ [ASSISTANT]: answer({ llm: CLAUDE, session_id: 's_abc' }) });
    await say(user, 'What are the symptoms of asthma?');
    await screen.findByText(/Written by Claude/);
    await say(user, 'How is it treated?');
    await waitFor(() => expect(server.to(ASSISTANT)).toHaveLength(2));
    expect(server.to(ASSISTANT)[1].body).toEqual({ message: 'How is it treated?', session_id: 's_abc' });
  });
  it('says when the local model answered because Claude could not', async () => {
    const llm = { ...CLAUDE, provider: 'ollama', model: 'qwen2.5:3b', fallback_from: 'anthropic', fallback_reason: 'rate_limited' };
    const warnings = [{ code: 'llm_fallback', message: 'Claude was not available, so a smaller local model wrote this answer from the same sources.' }];
    const { user } = setup({ [ASSISTANT]: answer({ llm, warnings }) });
    await say(user, 'What are the symptoms of asthma?');
    expect(await screen.findByText(/Written by the local model, because Claude was not available/)).toBeInTheDocument();
    expect(screen.getByText(/a smaller local model wrote this answer/)).toBeInTheDocument();
    expect(bubble()).not.toHaveTextContent('Written by Claude');
  });
  it('shows the reason when no answer could be written, and claims no author', async () => {
    const message = 'The AI writing service took too long to answer, so the closest source passage is shown instead.';
    const { user } = setup({ [ASSISTANT]: answer({ llm: { ...CLAUDE, status: 'timeout' }, answered: false, degraded: true, status: 'degraded_llm_unavailable', warnings: [{ code: 'llm_timeout', message }] }) });
    await say(user, 'What are the symptoms of asthma?');
    expect(await screen.findByText(/took too long to answer/)).toBeInTheDocument();
    expect(screen.queryByText(/Written by/)).not.toBeInTheDocument();
  });
  it('replies without the field (the local model, fixed text) name no model', async () => {
    const { user } = setup({ [ASSISTANT]: answer() });
    await say(user, 'What are the symptoms of asthma?');
    await screen.findByText(/Common symptoms of dengue include/);
    expect(screen.queryByText(/Written by/)).not.toBeInTheDocument();
  });
  it('an emergency reply looks the same as ever and names no model', async () => {
    const { user } = setup({ [ASSISTANT]: () => ({ json: { ...fixture('api_assistant_emergency'), llm: CLAUDE } }), 'POST /api/emergency/assistance': () => ({ json: fixture('api_emergency_assistance') }) });
    await say(user, 'I have severe chest pain');
    expect(await screen.findByText('This may be an emergency')).toBeInTheDocument();
    expect(screen.queryByText(/Written by/)).not.toBeInTheDocument();
  });
});

describe('server status with the Claude API', () => {
  it('says when the writing service is not set up, without naming settings or keys', async () => {
    setup({ 'GET /api/health': health({ provider: 'anthropic', model: 'claude-opus-5-5', configured: false, fallback: null }, 'degraded') });
    expect(await screen.findByText(/AI writing service is not set up on this server, so answers show text taken straight from trusted sources/)).toBeInTheDocument();
    expect(screen.getByText('Emergency detection still works.')).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/API_KEY|\.env/);
  });
  it('mentions the backup model when one is configured', async () => {
    setup({ 'GET /api/health': health({ provider: 'anthropic', model: 'claude-opus-5-5', configured: false, fallback: 'ollama' }, 'degraded') });
    expect(await screen.findByText(/written by the local backup model/)).toBeInTheDocument();
  });
  it('shows nothing when it is set up', async () => {
    const { server } = setup({ 'GET /api/health': health({ provider: 'anthropic', model: 'claude-opus-5-5', configured: true, fallback: null }) });
    await waitFor(() => expect(server.to('GET /api/health')).toHaveLength(1));
    expect(screen.queryByText(/writing service/)).not.toBeInTheDocument();
  });
});

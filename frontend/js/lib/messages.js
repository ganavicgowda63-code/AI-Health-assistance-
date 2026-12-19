// What the page says when something does not work. Plain words, no jargon, and in anything that could be an emergency the
// emergency number is never further away than one sentence.
import { ApiError } from '../api.js';
import { FACILITY_KINDS } from '../constants.js';
import { emergencyText } from './emergency.js';
import { pluralSeconds } from './format.js';
export function describeApiError(e, region) {
  const call = `If this is an emergency, call ${emergencyText(region)} now.`;
  if (!(e instanceof ApiError)) {
    return { kind: 'server', title: 'Something went wrong', message: `The page hit an unexpected problem. ${call}`, showEmergency: true };
  }
  switch (e.kind) {
    case 'network':
      return { kind: e.kind, title: "Can't reach the assistant", message: `The assistant server isn't answering. Check that it is running and try again. ${call}`, showEmergency: true };
    case 'timeout':
      return { kind: e.kind, title: 'Taking too long', message: `The assistant didn't answer in time. You can try again. ${call}`, showEmergency: true };
    case 'rate_limited':
      return {
        kind: e.kind,
        title: 'Slow down a little',
        message: `That was a lot of messages in a short time. Please wait ${pluralSeconds(e.retryAfter ?? 30)} and try again. ${call}`,
        showEmergency: true, // a shared network can hit the limit because of other people: never leave someone without the numbers
        retryAfter: e.retryAfter,
      };
    case 'too_large':
      return { kind: e.kind, title: 'Message too long', message: 'That message is too long to send. Please shorten it.', showEmergency: false };
    case 'invalid':
      return { kind: e.kind, title: "That couldn't be sent", message: e.message || 'The message was not accepted. Please change it and try again.', showEmergency: false };
    case 'aborted':
      return { kind: e.kind, title: 'Stopped', message: 'You stopped this request. Nothing was answered.', showEmergency: false };
    default:
      return { kind: e.kind, title: 'Something went wrong on our side', message: `The assistant had a problem. You can try again. ${call}`, showEmergency: true };
  }
}
const label = (kind) => FACILITY_KINDS.find((k) => k.code === kind)?.search ?? 'places';
export function describeFailure(reason, kind, retryAfter) {
  switch (reason) {
    case 'denied':
      return 'Your location is off or blocked for this page. Turn on Location in your phone or computer settings, allow it for this site (the lock icon next to the address), then tap Try again. Or search by area below.';
    case 'unavailable':
      return "Your device couldn't work out where you are. Turn on Location (GPS) in your device settings, then tap Try again. Or search by area below.";
    case 'timeout':
      return 'Finding your location took too long. Make sure Location (GPS) is turned on in your device settings, then tap Try again. Or search by area below.';
    case 'insecure':
      return 'Browsers only share location with secure (HTTPS) pages. Search by area below instead.';
    case 'unsupported':
      return "This browser can't share its location. Search by area below instead.";
    case 'place_not_found':
      return "I couldn't find that place. Check the spelling or add the city name.";
    case 'none_found':
      return `No ${label(kind)} turned up nearby in the map data. Try a wider area, or open the map link.`;
    case 'rate_limited':
      return `Too many searches in a short time. Please wait ${pluralSeconds(retryAfter ?? 30)} and try again.`;
    case 'network':
      return "Can't reach the assistant server right now. Open the map link below instead.";
    case 'aborted':
      return 'The search was stopped.';
    default:
      return "The map service didn't answer. Try again in a moment, or open the map link below.";
  }
}

/**
 * A failed request on a page that is not the chat, in plain words. The server's own messages are used for 422 and 503 because they are
 * written to be shown (specific, no paths, no exception text; the 503 texts already carry the emergency number where it matters).
 * Returns { tone, title, message, retry }.
 */
export function describeRequestError(e, what = 'this information') {
  const noun = what.charAt(0).toUpperCase() + what.slice(1);
  if (!(e instanceof ApiError)) return { tone: 'warn', title: 'Something went wrong', message: 'The page hit an unexpected problem. Please try again.', retry: true };
  switch (e.kind) {
    case 'network':
      return { tone: 'warn', title: "Can't reach the server", message: "The server isn't answering. Check that it is running, then try again. If this is an emergency, call 112.", retry: true };
    case 'timeout':
      return { tone: 'warn', title: 'Taking too long', message: `${noun} did not arrive in time. You can try again.`, retry: true };
    case 'rate_limited':
      return { tone: 'warn', title: 'Too many requests', message: `Please wait ${pluralSeconds(e.retryAfter ?? 30)} and try again.`, retry: true };
    case 'not_found':
      return { tone: 'info', title: 'Not found', message: e.message && e.message !== 'Not found.' ? e.message : `${noun} could not be found.`, retry: false };
    case 'invalid':
      return { tone: 'warn', title: 'That request was not accepted', message: e.message || 'Please check what you entered and try again.', retry: false };
    case 'too_large':
      return { tone: 'warn', title: 'Too much to send', message: 'That request is too large. Please shorten it.', retry: false };
    case 'aborted':
      return { tone: 'info', title: 'Stopped', message: 'You stopped this request.', retry: true };
    default:
      return {
        tone: 'warn',
        title: 'Not available right now',
        message: e.status === 503 && e.message ? e.message : `${noun} could not be loaded. Please try again in a moment.`,
        retry: true,
      };
  }
}

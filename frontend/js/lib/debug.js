// Developer view: add ?debug=1 to the address (before the #) to see how a reply was made. Ordinary visitors do not see it.
export const isDebug = () => new URLSearchParams(window.location.search).has('debug');

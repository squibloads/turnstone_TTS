// ===========================================================================
//  auth bridge — the page's one auth.js instance, for modules both panes import
//
//  The interactive pane's host (shell.js) imports ./auth.js.  The standalone
//  coordinator page instead loads auth.js by a version-stamped tag, and its
//  pane reaches auth through the window bridge.  To the browser a module URL
//  with a different query is a second module instance, with the same storage
//  and its own change listeners, so a module both panes import cannot import
//  ./auth.js: on the coordinator page that import would be the second
//  instance.  It imports these instead, which forward to the instance the page
//  loaded.  window is read at each call, so load order does not matter.
//
//  ES module.
// ===========================================================================

export function authFetch(url, init) {
  return window.authFetch(url, init);
}

export function authGeneration() {
  return window.authGeneration();
}

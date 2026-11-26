/** Load the page again: after a sign-out, the sign-in screen. */
export function reloadPage() {
  window.location.reload()
}

/** How long a message said at a sign-out stays on screen before the page is loaded again (ms): a toast's whole time,
 *  so that it is read before it goes. */
export const READ_FOR = 6000

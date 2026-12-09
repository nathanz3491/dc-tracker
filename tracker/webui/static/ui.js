/* Pieces of the console's frame that every view draws the same way.
 *
 * The page header used to be written four times — `Eyebrow` in app.js and a
 * `Heading` in each of three view files — as a mono "FIG. 03 — CAPEX" overline over
 * a 30px serif question. It read as a magazine; a reader checking a number wants to
 * know which page they are on and how current it is. So every page now opens the
 * same way: the page's name, the question it answers as one muted line, and the
 * longer explanation behind an "About this page" toggle.
 *
 * `figure` keeps its old spelling ("fig. 03 — capex") so no caller changed meaning:
 * the part after the dash is the page's name. A figure without one ("admin", "your
 * account") is a section label, and the title is the name.
 */

const html = htm.bind(React.createElement);
const { useState } = React;

function pageName(figure, title) {
  const match = /^fig\.\s*\d+\s*[—-]\s*(.+)$/i.exec(figure || "");
  if (!match) return { name: title, sub: null };
  const name = match[1].trim();
  return { name: name.charAt(0).toUpperCase() + name.slice(1), sub: title };
}

export function PageHead({ figure, title, children, actions }) {
  const [open, setOpen] = useState(false);
  const { name, sub } = pageName(figure, title);
  return html`
    <header class="dc-pagehead">
      <div class="dc-pagehead-row">
        <h1 class="dc-pagehead-title">${name}</h1>
        ${children && html`
          <button type="button" class="dc-pagehead-about" aria-expanded=${open}
                  onClick=${() => setOpen(!open)}>${open ? "Hide" : "About this page"}</button>`}
        ${actions && html`<div class="dc-pagehead-actions">${actions}</div>`}
      </div>
      ${sub && html`<p class="dc-pagehead-sub">${sub}</p>`}
      ${children && open && html`<div class="dc-intro">${children}</div>`}
    </header>`;
}

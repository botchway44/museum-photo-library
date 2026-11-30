import {useEffect, useState, type ReactNode} from 'react';
import {Link, useLocation} from 'react-router';
import {Button} from '@astryxdesign/core/Button';
import {Kbd} from '@astryxdesign/core/Kbd';
import {useShellData} from '../data/ShellData';

interface Topic {id: string; label: string; body: (contact: string) => ReactNode}

/** Plain-language meanings of the words that appear on screen. None of them says anything the computer has not been checked on. */
export const GLOSSARY: [string, string][] = [
  ['Box', 'The rectangle drawn around one face in a photograph. The computer draws some; you can draw your own and move or resize any box.'],
  ['Accept, Reject, Cannot tell', 'Your answer for a box the computer drew: yes it is a face, no it is not, or you cannot tell (too small, too blurry).'],
  ['First pass (without suggestions)', 'For a few photographs the site hides the computer’s boxes and suggestions so that you look on your own first. On some older screens this is called “blind”.'],
  ['Second pass (with suggestions)', 'After you finish a first-pass photograph you may show the computer’s boxes and go over them. Once you do, your first pass is locked and cannot be changed.'],
  ['Looks closer to', 'The computer finds two faces more alike than others. It is a suggestion to check, never a statement of who someone is.'],
  ['How alike', 'A number such as 0.42 for how alike the computer finds two faces. Higher means more alike. It is not a chance of being the same person.'],
  ['File name says', 'Many photographs have a name in their file name. It is only a lead and can be wrong, so it is always shown as “file name says (provisional)”.'],
  ['Album folder', 'Photographs filed together in one folder. That says nothing about who is in them.'],
  ['Proposed', 'Suggested by the computer or by one reviewer, not yet checked by others.'],
  ['Confirmed', 'At least two different reviewers agree and nobody disagrees.'],
  ['Not sure / Skip for now', 'Honest answers that help the team. Nobody checks how many you use.'],
  ['Same picture, same sitting', '“Same picture” is a copy, scan or crop of one photograph. “Same sitting” means the same people photographed again moments later.'],
  ['Marked done / skipped', 'A photograph in Face labelling is finished when you press Image done, or skipped with a reason (for example, no faces visible).'],
];

const kbd = (k: string) => <Kbd keys={k} />;

/** The Help topics, one at a time so the screen never scrolls as a page. A link such as /app/help#photosearch opens that topic. */
export const TOPICS: Topic[] = [
  {id: 'start', label: 'Start here', body: () => (
    <>
      <p>This site helps the museum team check what a computer program guessed about the photograph collection. You look at photographs and answer short questions. Your answers are what make the guesses trustworthy. A few minutes is a real help, and you can stop at any time.</p>
      <p className="kiosk-callout" id="no-wrong"><strong>There are no wrong answers.</strong> If you are not sure, press <em>Not sure</em> or <em>Skip for now</em>. An honest “not sure” helps us more than a guess, and nobody checks how many you skip.</p>
    </>)},
  {id: 'tasks', label: 'The tasks', body: () => (
    <>
      <p>Open <strong>Tasks</strong> from Home or from the menu. Each task is a picture tile that says how many questions you have answered. The first task that still has questions is the big tile. On Home, Tasks, and Browse the tiles sit in rows that slide sideways: press the round arrow at the edge, swipe, or press the left and right arrow keys. The two small squares at the top right make the tiles larger (fewer on the screen) or smaller (more on the screen). Your choice is remembered on this device.</p>
      <h3>Same person?</h3>
      <p>You see two faces cut out of different photographs. Say whether they look like the same person, different people, or that you are not sure. People age and change clothes and photographic style, so “not sure” is common and fine. Judge from the faces, not from a name you may have heard. <span className="kiosk-soft">Rough guess: about 10 seconds each.</span></p>
      <h3>Name read from the photo (is the name on the photo read right?)</h3>
      <p>Some photographs have a name printed or written on them. The computer read it and shows you its reading next to a picture of the caption. Say whether the reading is right. The reading is a machine guess and may be wrong. If the photograph has several faces, tap the face the caption belongs to. If the reading is wrong you may type the right name. Names that come from a photograph’s file name were written by the museum and are not asked again. There may be very few of these, or none. <span className="kiosk-soft">Rough guess: about 20 seconds each.</span></p>
      <h3>Same photograph?</h3>
      <p>Two scans are shown. Say whether they are the same picture (a copy, or the same print scanned twice), the same sitting but a different frame or pose, or two different photographs. <span className="kiosk-soft">Rough guess: about 20 seconds each.</span></p>
      <h3>Same name? (spelling check)</h3>
      <p>Two spellings of a name appear in the file names, for example Gracie and Grace, or a nickname or a title. Say whether they are the same person. A few example photographs are shown under each spelling to help. <span className="kiosk-soft">Rough guess: about 25 seconds each.</span></p>
      <h3>Face labelling</h3>
      <p>For each photograph, mark every face with a box and, where you can tell, add the person’s name and how sure you are. The page links the written rules (“Full rules”) so everyone marks faces the same way. <Link to="/policy">Read the full labelling rules</Link>; the Back button brings you to the same photograph.</p>
      <p><strong>First pass without suggestions.</strong> For a few photographs the site deliberately hides the computer’s suggestions (on some screens this is called “blind”). You mark the faces you can see on your own first. After you finish such a photograph you may choose to show the computer’s boxes and compare. This lets us find out honestly what people see compared with what the computer finds.</p>
      <p><strong>With suggestions.</strong> On the other photographs the computer’s boxes are shown and you accept, fix or reject each one. Where the site suggests “looks like” names, treat them as leads. Some of the computer’s suggestions will be wrong, so please answer from what you see. <span className="kiosk-soft">Rough guess: about 2 to 3 minutes a photograph.</span></p>
      <h3>Browse and the look-alike map</h3>
      <p>Optional. Look around the collection by name or album folder, see which photographs the computer finds similar, and flag or comment on anything that looks wrong. Do this last: it shows the computer’s suggestions, which could influence your answers in the other tasks.</p>
      <h3>Family (Collection, Looks closer to, Family tree)</h3>
      <p>Optional. Three more ways to look around: the collection level by level, the photographs and people the computer finds closest to one you pick, and the relationships that reviewers have entered. Like Browse, they show the computer’s suggestions and other reviewers’ agreed answers, so they are best done last.</p>
    </>)},
  {id: 'browse', label: 'Browse and the map', body: () => (
    <>
      <p><strong>Browse</strong> lists the photographs with their names underneath. Names come from the file names, so they are only a lead: the page always says “file name says (provisional)”. Use the search box for a name, a file name or an album folder, or switch to <em>Names</em> (an A to Z list of the names) or <em>Album folders</em>. An album folder is context only: photographs filed together are not necessarily of related people. Click a photograph to preview it. The preview has <em>Open full page</em>, so you can look before you leave the list.</p>
      <p>On a photograph’s own page you see the picture with its face boxes and, for each face, the photographs it <em>looks similar</em> to, with the name from that photograph’s file name and a number such as 0.24. The number says how alike the computer finds two faces. It is not a probability and not a name: two different people can score high, and the same person can score low. <em>More like this</em> lets you follow the nearest faces from photograph to photograph, with a trail you can step back along. <em>Flag / comment</em> is where you tell us a name is wrong, a box is not a face, or a photograph is a duplicate.</p>
      <p>The <strong>graph</strong> draws those suggestions as a map. A round picture is a photograph; in the overview a person (by file name) or an album folder is one picture. <em>Dashed grey</em> lines are the computer’s suggestions that two faces look similar and nobody has checked. <em>Solid green</em> means at least two reviewers answered “same person” to the same pair and nobody disagreed. <em>Red dotted</em> means at least two reviewers said they are different people. A thicker line means a higher similarity. Click a picture to preview it, double-click to centre the graph on it, drag to move, scroll to zoom, and press <em>Fit</em> to see everything. “Minimum similarity” only hides weak suggestions on the screen; it is not a rule about who is who.</p>
      <p className="kiosk-callout">Nothing on these pages says who anyone is. A line is a proposal until reviewers have answered it, and a family relationship cannot be seen from faces at all. Browse shows other reviewers’ agreed answers, so it is best done after your own tasks.</p>
    </>)},
  {id: 'trees', label: 'Family', body: () => (
    <>
      <p><strong>Collection</strong> opens the collection one level at a time with big picture tiles: <em>album folder</em>, then <em>person</em> (the name from the file names, so provisional), then <em>photograph</em>, then <em>face</em>. Every tile says how many people, photographs and faces are inside it. Tap a tile to go one level down; <em>Up one level</em> goes back. Folders and names are only context: they do not say who is in a photograph.</p>
      <p><strong>Looks closer to</strong> starts from a person or a photograph that you pick. Its branches are the photographs or people that the computer finds closest, strongest first, and below each branch the ones closest to that branch (two levels at most). Each branch says <em>looks closer to</em> the one above, with a similarity number. That is the computer’s proposal, not an identity. A small tag says whether reviewers have checked it. A photograph or person appears only once in a tree, and copies of the same photograph are never offered as a branch.</p>
      <p>The <strong>Family tree</strong> shows only relationships that reviewers have entered: parent, child, spouse or sibling. <em>Propose a relationship</em> opens a small form: pick the two people from the list of known names, say how they are related and, if you like, where you know it from (only you and the project lead see that note). Enter only what you know from a source: a record, a caption, the family. A resemblance between faces is not a source, and the computer never works a relationship out from faces, from an album folder or from a shared name. A relationship is <em>confirmed</em> (solid green line) when at least two different reviewers agree and nobody disagrees; until then it is <em>proposed</em> (dashed amber line, tagged “proposed”). Open a line to agree, disagree or take back your own answer. Other reviewers’ names and notes are never shown.</p>
      <p className="kiosk-callout">None of these pages can tell you who anyone is. Names come from file names and are provisional, “looks closer to” is a suggestion, and a family line exists only because a person entered it.</p>
    </>)},
  {id: 'photosearch', label: 'Find faces', body: () => (
    <>
      <p>Only if your team has switched it on. If <em>Find faces</em> appears in the menu, you can choose one photograph from your own computer and see which faces of the collection <em>look closer</em> to each face in it. The computer finds the faces in your photograph, then lists the nearest faces in the collection, strongest first, each with a thumbnail, the name from that photograph’s file name (provisional) and a similarity number. Open a result to see it larger.</p>
      <ul>
        <li><strong>Your photograph is not kept.</strong> It is sent to the server, looked at in memory and thrown away as soon as the answer is ready. It is not saved on the server, not added to the collection and not written to any log; only the fact that a search happened (with a count) is recorded.</li>
        <li><strong>Results are proposals.</strong> “Looks closer to” compares how faces look with a pretrained model. It does not say who anyone is, and two different people can score high. Nothing you find here is an answer until reviewers have checked it.</li>
        <li><strong>Only use photographs the museum allows you to use here.</strong> If you are unsure, ask your project lead first.</li>
        <li>Use a JPEG, PNG or WebP photograph under 8 MB. You can search a few times a minute and a limited number of times an hour. Photographs held back for the first pass without suggestions are never searched or shown.</li>
      </ul>
    </>)},
  {id: 'words', label: 'Words we use', body: () => (
    <dl className="kiosk-glossary" id="glossary">
      {GLOSSARY.map(([t, d]) => <div key={t}><dt>{t}</dt><dd>{d}</dd></div>)}
    </dl>)},
  {id: 'saving', label: 'Saving and undo', body: () => (
    <ul>
      <li>Every answer is saved automatically. A small <em>Saved</em> message appears at the bottom of the screen after each answer.</li>
      <li>Made a slip? Press {kbd('Z')} or tap <em>Undo</em> in the <em>Saved</em> message (or under <em>More</em>) to take back your last answer. You can also go back with the arrow keys or the Back button and change an answer.</li>
      <li>If the connection drops, your answers stay on the page and are sent when the connection comes back. Please keep the tab open until the <em>Saved</em> message appears.</li>
      <li>Zoom in on a photograph with the {kbd('plus')} and {kbd('-')} buttons on it, by double-clicking, or by pinching on a tablet. Drag to move around, and the corner button with the four corners shows the whole picture again.</li>
      <li>Press {kbd('?')} on a task page for the list of keyboard shortcuts. You never have to use them.</li>
    </ul>)},
  {id: 'data', label: 'Your answers', body: () => (
    <ul>
      <li>Your answers, notes and comments are stored on the project’s private server under your username. The project team can see them, and they are put together with other reviewers’ answers to check the computer’s guesses and to build a list of confirmed names.</li>
      <li>Nothing you do is posted publicly, and the site loads nothing from other companies’ websites.</li>
      <li>The photographs shown here belong to the museum. Please do not take screenshots or copies, or share the address or your password.</li>
      <li>How long answers are kept is agreed with the museum. Ask your project lead if you want to know more, or want your answers removed.</li>
      <li>On a shared computer, always choose <em>Sign out</em> (the arrow-out-of-a-box icon at the right of the bottom bar).</li>
    </ul>)},
  {id: 'contact', label: 'Who to contact', body: contact => (
    <>
      <p id="contact-line">{contact ? 'Contact: ' + contact + ' (the person who gave you your login can also help).' : 'Ask the person who gave you your login (your project lead).'}</p>
      <p>If you are locked out, ask them to reset your password. If something on a page looks broken, tell them what you were doing and what the page said.</p>
    </>)},
];

export function Help() {
  const {overview} = useShellData();
  const loc = useLocation();
  const fromHash = loc.hash.replace(/^#/, '');
  const [topic, setTopic] = useState(TOPICS.some(t => t.id === fromHash) ? fromHash : TOPICS[0].id);
  useEffect(() => { if (TOPICS.some(t => t.id === fromHash)) setTopic(fromHash); }, [fromHash]);
  const current = TOPICS.find(t => t.id === topic) ?? TOPICS[0];
  return (
    <div className="kiosk-help">
      <h1 className="kiosk-title">Help</h1>
      <div className="kiosk-helpbody">
        <nav className="kiosk-topics" aria-label="Help topics">
          {TOPICS.map(t => (
            <Button key={t.id} label={t.label} size="lg" variant={t.id === topic ? 'primary' : 'secondary'} aria-pressed={t.id === topic} onClick={() => setTopic(t.id)} />
          ))}
        </nav>
        <section className="kiosk-prose" aria-labelledby="help-topic" tabIndex={-1}>
          <h2 id="help-topic" className="kiosk-subtitle">{current.label}</h2>
          {current.body(overview?.contact ?? '')}
        </section>
      </div>
    </div>
  );
}

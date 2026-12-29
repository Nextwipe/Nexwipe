import { Printer } from "lucide-react";
import confirmPng from "@/assets/eraser-guide/confirm.png";
import erasedPng from "@/assets/eraser-guide/erased.png";
import erasingPng from "@/assets/eraser-guide/erasing.png";
import practicePng from "@/assets/eraser-guide/practice.png";
import readyPng from "@/assets/eraser-guide/ready.png";
import waitingPng from "@/assets/eraser-guide/waiting.png";
import { Button } from "@/components/ui/button";
import { EraserNotice } from "@/components/nd/eraser-notice";
import { PageHeader } from "@/components/nd/page";
import * as g from "@/lib/eraser-guide";

const IMAGES: Record<g.GuideImage, string> = {
  waiting: waitingPng,
  ready: readyPng,
  confirm: confirmPng,
  erasing: erasingPng,
  erased: erasedPng,
  practice: practicePng,
};

const PARTS = [
  ["rules", "Five safety rules"],
  ["admins", "For admins"],
  ["technicians", "For technicians"],
  ["wrong", "When something is wrong"],
  ["trainer", "For the trainer"],
  ["cards", "Bench cards"],
] as const;

export function EraserGuide() {
  return (
    <div className="space-y-10">
      <PageHeader
        title="Training guide"
        description="How to make a stick, erase a laptop and read the result. Print it or save it as PDF; the last two pages are the bench cards."
        actions={
          <Button className="print:hidden" onClick={() => window.print()}>
            <Printer /> Print or save as PDF
          </Button>
        }
      />
      <EraserNotice>{g.NOT_YET}</EraserNotice>
      <nav aria-label="Parts of this guide" className="print:hidden">
        <ol className="flex flex-wrap gap-x-5 gap-y-2 text-sm">
          {PARTS.map(([id, title], i) => (
            <li key={id}>
              <a className="text-primary underline underline-offset-4" href={`#${id}`}>
                {i + 1}. {title}
              </a>
            </li>
          ))}
        </ol>
      </nav>

      <Part n={0}>
        <p>
          NexWipe Eraser is a USB stick. You start a laptop from it, and it erases the drives inside
          that laptop, so the laptop can be sold or given away.
        </p>
        <ol className="space-y-3">
          {g.SAFETY_RULES.map((r, i) => (
            <li key={r.rule} className="break-inside-avoid rounded-lg border border-border p-4">
              <p className="text-base font-semibold text-foreground">
                {i + 1}. {r.rule}
              </p>
              <p>{r.why}</p>
            </li>
          ))}
        </ol>
      </Part>

      <Part n={1}>
        <H3>Make a stick (once per stick)</H3>
        <Steps items={g.MAKE_STICK} />
        <H3>Approve a stick</H3>
        <Steps items={g.APPROVE_STICK} />
        <Picture name="waiting" />
        <H3>What the 30 days mean</H3>
        <p>{g.THIRTY_DAYS}</p>
        <H3>The setup file changes</H3>
        <p>{g.NEW_SETUP_FILE}</p>
        <H3>A stick is lost or stolen</H3>
        <Steps items={g.LOST_STICK} />
      </Part>

      <Part n={2}>
        <ol className="space-y-5">
          {g.ERASE_LAPTOP.map((s, i) => (
            <li key={s.step} className="break-inside-avoid space-y-2">
              <p>
                <b className="text-foreground">Step {i + 1}.</b> {s.step}
              </p>
              {s.image && <Picture name={s.image} />}
            </li>
          ))}
        </ol>
      </Part>

      <Part n={3}>
        <Table
          id="bar-messages"
          caption="The bar at the top of the laptop screen"
          rows={g.SCREEN_STATES.map((s) => [s.title, s.todo])}
        />
        <Table
          id="drive-messages"
          caption="Messages next to a drive"
          rows={g.DRIVE_MESSAGES.map((m) => [m.shown ?? m.says.replace(/([^.])$/, "$1 …"), m.todo])}
        />
        <p className="font-medium text-foreground">{g.CANNOT_ERASE}</p>
      </Part>

      <Part n={4}>
        <H3>A 30-minute session</H3>
        <ol className="list-decimal space-y-2 pl-5">
          {g.SESSION.map((s) => (
            <li key={s.what}>
              <b className="text-foreground">{s.minutes} minutes.</b> {s.what}
            </li>
          ))}
        </ol>
        <p>{g.PRACTICE_NOTE}</p>
        <Picture name="practice" />
        <H3>Ten questions</H3>
        <ol className="list-decimal space-y-3 pl-5">
          {g.QUIZ.map((q) => (
            <li key={q.q} className="break-inside-avoid">
              <p className="font-medium text-foreground">{q.q}</p>
              <p>Answer: {q.a}</p>
            </li>
          ))}
        </ol>
      </Part>

      <section id="cards" className="space-y-6">
        <h2 className="text-xl font-semibold text-foreground print:hidden">6. {PARTS[5][1]}</h2>
        {g.CARDS.map((c) => (
          <section
            key={c.title}
            aria-label={c.title}
            className="max-w-3xl break-inside-avoid break-before-page rounded-lg border-2 border-foreground p-6 print:text-xl"
          >
            <h3 className="text-2xl font-semibold text-foreground">NexWipe Eraser: {c.title}</h3>
            <ol className="mt-4 list-decimal space-y-4 pl-8 text-foreground">
              {c.lines.map((l) => (
                <li key={l}>{l}</li>
              ))}
            </ol>
          </section>
        ))}
      </section>
    </div>
  );
}

function Part({ n, children }: { n: number; children: React.ReactNode }) {
  const [id, title] = PARTS[n]!;
  return (
    <section id={id} className="max-w-3xl space-y-4 text-sm leading-relaxed text-muted-foreground">
      <h2 className="break-after-avoid text-xl font-semibold text-foreground">
        {n + 1}. {title}
      </h2>
      {children}
    </section>
  );
}

const H3 = ({ children }: { children: React.ReactNode }) => (
  <h3 className="break-after-avoid pt-2 text-base font-semibold text-foreground">{children}</h3>
);

const Steps = ({ items }: { items: string[] }) => (
  <ol className="list-decimal space-y-2 pl-5">
    {items.map((t) => (
      <li key={t}>{t}</li>
    ))}
  </ol>
);

const Picture = ({ name }: { name: g.GuideImage }) => (
  <figure className="break-inside-avoid">
    <img
      src={IMAGES[name]}
      alt={g.IMAGE_ALT[name]}
      className="w-full rounded-lg border border-border print:max-w-[13cm]"
    />
    <figcaption className="mt-1 text-xs">Example of the laptop screen.</figcaption>
  </figure>
);

function Table({ id, caption, rows }: { id: string; caption: string; rows: string[][] }) {
  return (
    <div
      role="region"
      aria-labelledby={id}
      tabIndex={0}
      className="overflow-x-auto rounded-lg border border-border print:overflow-visible"
    >
      <table className="w-full text-sm">
        <caption id={id} className="px-3 py-2 text-left font-semibold text-foreground">
          {caption}
        </caption>
        <thead className="border-y border-border text-left text-xs uppercase tracking-wide">
          <tr>
            <th scope="col" className="w-2/5 px-3 py-2 font-medium">
              The screen says
            </th>
            <th scope="col" className="px-3 py-2 font-medium">
              What to do
            </th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {rows.map(([says, todo]) => (
            <tr key={says} className="break-inside-avoid align-top">
              <th scope="row" className="px-3 py-2 text-left font-medium text-foreground">
                {says}
              </th>
              <td className="px-3 py-2">{todo}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

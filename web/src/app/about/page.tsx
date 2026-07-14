import Link from "next/link";

function Step({ n, title, children }: { n: string; title: string; children: React.ReactNode }) {
  return (
    <li className="panel p-5">
      <div className="flex items-center gap-3">
        <span className="flex h-7 w-7 items-center justify-center rounded-full border border-accent/40 bg-accent/10 font-mono text-xs text-accent">
          {n}
        </span>
        <h3 className="font-semibold text-mist-100">{title}</h3>
      </div>
      <p className="mt-3 text-sm leading-relaxed text-mist-300">{children}</p>
    </li>
  );
}

export default function AboutPage() {
  return (
    <div className="mx-auto max-w-3xl">
      <h1 className="text-3xl font-bold tracking-tight text-mist-100">How PROVENANCE works</h1>
      <p className="mt-3 text-mist-300">
        PROVENANCE decides whether a public GitHub repository substantially replicates a project
        already in its registry. The judgment is made by multiple independent AI validators, and the
        result is written permanently to the GenLayer chain.
      </p>

      <ol className="mt-8 space-y-3">
        <Step n="1" title="The leader fetches the repository once">
          One validator — the leader — fetches the repository&apos;s README and its main source files,
          then forms a fingerprint: core idea, infrastructure, key mechanics. It fetches{" "}
          <em>once</em>, and the fetched bytes travel to every other validator inside its result.
          If each validator fetched independently they would all see slightly different bytes and
          could never agree.
        </Step>
        <Step n="2" title="Validators independently re-judge the same evidence">
          Every validator re-runs the judgment on that pinned evidence with its own LLM call. They
          do not rubber-stamp the leader; each forms its own verdict. That is what makes the result
          a consensus rather than one model&apos;s opinion.
        </Step>
        <Step n="3" title="Consensus is on the verdict — not the prose">
          Validators must agree on two things only: the <strong>verdict tier</strong> (ORIGINAL,
          DERIVATIVE, LIKELY_COPY) and <strong>which registered project</strong> it most resembles.
          The similarity score and the written reasoning are stored for you to read, but they are{" "}
          <strong>not</strong> compared. Identical prompts drift tens of points between calls and
          produce entirely different sentences; gating consensus on either would hang the
          transaction forever.
        </Step>
        <Step n="4" title="Same category is not the same project">
          Two escrow apps are not copies of each other. Sharing a category, a chain, a language or a
          boilerplate template is not copying. The adjudicator is asked to judge the specific idea
          and the specific mechanics — not the genre.
        </Step>
        <Step n="5" title="Original projects join the registry">
          A repository judged ORIGINAL is registered, so the corpus grows and every future check is
          measured against more prior art. DERIVATIVE and LIKELY_COPY verdicts are recorded
          permanently but are <em>not</em> registered.
        </Step>
      </ol>

      <h2 className="mt-12 text-xl font-bold text-mist-100">Honest limitations</h2>
      <div className="panel mt-4 space-y-3 p-5 text-sm leading-relaxed text-mist-300">
        <p>
          <strong className="text-mist-100">Checks can take minutes, and can fail.</strong>{" "}
          Bradbury&apos;s transaction completion is intermittent and time-correlated: a transaction can
          time out before any validator votes, regardless of how much work it does. When a
          transaction is confirmed terminal and no verdict was stored, it can be retried safely.
        </p>
        <p>
          <strong className="text-mist-100">A retry is never automatic.</strong> We only offer one
          after proving, against the chain, that the previous transaction reached a terminal failure
          and that no verdict was stored. If we cannot read the chain, retry stays disabled — an
          unreadable state is not an empty one, and guessing could register a repository twice.
        </p>
        <p>
          <strong className="text-mist-100">The score is informational.</strong>{" "}
          It is the leader&apos;s number. Do not read it as an agreed measurement.
        </p>
      </div>

      <Link href="/" className="btn-primary mt-8">Check a repository →</Link>
    </div>
  );
}

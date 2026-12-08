import { useRef, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../../api/client";
import { useList, useRefresh } from "../../api/hooks";
import type { FormSummary, FormType } from "../../api/types";
import { useAuth } from "../../auth";
import { Empty, Field, LoadError, Modal, PageHeader, Pill, useToast } from "../../ui/kit";
import { slugKey } from "../../lib/fieldTypes";
import { ImportDialog } from "./builder/ImportForm";
import { keys } from "../../api/keys";

const TYPE_LABEL: Record<FormType, string> = {
  booking: "Booking form",
  start: "Start form",
  end: "End form",
  review: "Review form (Ops only)",
  custom: "Inspection form",
  entry: "Filled on its own",
};
const SYSTEM_ORDER: FormType[] = ["booking", "start", "end", "review"];

function Versions({ x }: { x: FormSummary }) {
  return (
    <>
      <td>{x.published_version ? <Pill tone="ok">v{x.published_version.number}</Pill> : <Pill tone="warn">Not published</Pill>}</td>
      <td>{x.draft_version ? <Pill tone="warn">Draft v{x.draft_version.number}</Pill> : <span className="muted">—</span>}</td>
    </>
  );
}

export function Forms() {
  const { can } = useAuth();
  const { fail } = useToast();
  const nav = useNavigate();
  const refresh = useRefresh();
  const forms = useList<FormSummary>(keys.forms(), "forms");
  const [open, setOpen] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const [bundle, setBundle] = useState<unknown>(null);
  const [f, setF] = useState({ name: "", key: "", type: "custom" as "custom" | "entry", entry_prefix: "" });
  const [keyEdited, setKeyEdited] = useState(false); // until the Admin types a key, it follows the name
  const create = useMutation({
    mutationFn: () => api<FormSummary>("forms", { body: f }),
    onSuccess: (r) => {
      void refresh(keys.forms());
      nav(`/forms/${r.id}`);
    },
    onError: fail,
  });
  const system = SYSTEM_ORDER.map((t) => (forms.data ?? []).find((x) => x.type === t)).filter((x): x is FormSummary => !!x);
  const custom = (forms.data ?? []).filter((x) => x.type === "custom");
  const own = (forms.data ?? []).filter((x) => x.type === "entry");
  return (
    <>
      <PageHeader title="Form builder">
        {can("forms.promote") && <button onClick={() => file.current?.click()}>Import</button>}
        {can("forms.edit") && (
          <button className="primary" onClick={() => setOpen(true)}>
            New form
          </button>
        )}
      </PageHeader>
      {forms.isError && <LoadError error={forms.error} what="forms" onRetry={forms.refetch} />}
      <input
        ref={file}
        type="file"
        accept="application/json,.json"
        aria-label="Form file to import"
        hidden
        onChange={async (e) => {
          const f = e.target.files?.[0];
          e.target.value = "";
          if (!f) return;
          try {
            setBundle(JSON.parse(await f.text()));
          } catch {
            fail(new Error("That file is not a Vayu form file."));
          }
        }}
      />
      <section className="table-card" style={{ marginBottom: 16 }}>
        <div className="table-title stacked">
          <h2>System forms</h2>
          <p>Always there: the booking, and the start and end of every inspection.</p>
        </div>
        <table className="rows" aria-label="System forms">
          <thead>
            <tr>
              <th>Name</th>
              <th>Live version</th>
              <th>Draft</th>
            </tr>
          </thead>
          <tbody>
            {system.map((x) => (
              <tr key={x.id} className="click" onClick={() => nav(`/forms/${x.id}`)}>
                {/* the Admin may rename a system form: the muted label still says which one it is */}
                <td>
                  <Link className="cell-main" to={`/forms/${x.id}`} onClick={(e) => e.stopPropagation()}>
                    {x.name}
                  </Link>{" "}
                  <span className="muted small">{TYPE_LABEL[x.type]}</span>
                </td>
                <Versions x={x} />
              </tr>
            ))}
          </tbody>
        </table>
      </section>
      <section className="table-card">
        <div className="table-title stacked">
          <h2>Inspection forms</h2>
          <p>What experts fill in, one per kind of inspection.</p>
        </div>
        <table className="rows" aria-label="Custom forms">
          <thead>
            <tr>
              <th>Name</th>
              <th>Live version</th>
              <th>Draft</th>
            </tr>
          </thead>
          <tbody>
            {custom.map((x) => (
              <tr key={x.id} className="click" onClick={() => nav(`/forms/${x.id}`)}>
                <td>
                  <Link className="cell-main" to={`/forms/${x.id}`} onClick={(e) => e.stopPropagation()}>
                    {x.name}
                  </Link>
                  {!x.is_active && (
                    <>
                      {" "}
                      <Pill>Switched off</Pill>
                    </>
                  )}
                </td>
                <Versions x={x} />
              </tr>
            ))}
          </tbody>
        </table>
        {custom.length === 0 && <Empty title="No inspection forms yet">Create one for each kind of inspection.</Empty>}
      </section>
      <section className="table-card" style={{ marginTop: 16 }}>
        <div className="table-title stacked">
          <h2>Filled on their own</h2>
          <p>No booking. Admin and Ops fill them under Work → Forms.</p>
        </div>
        <table className="rows" aria-label="Forms filled on their own">
          <thead>
            <tr>
              <th>Name</th>
              <th>Entry ID</th>
              <th>Ops see</th>
              <th>Live version</th>
              <th>Draft</th>
            </tr>
          </thead>
          <tbody>
            {own.map((x) => (
              <tr key={x.id} className="click" onClick={() => nav(`/forms/${x.id}`)}>
                <td>
                  <Link className="cell-main" to={`/forms/${x.id}`} onClick={(e) => e.stopPropagation()}>
                    {x.name}
                  </Link>
                  {!x.is_active && (
                    <>
                      {" "}
                      <Pill>Switched off</Pill>
                    </>
                  )}
                </td>
                <td className="mono">{x.entry_prefix}0001…</td>
                <td>{x.ops_see === "own" ? "Only their own" : "Everyone's"}</td>
                <Versions x={x} />
              </tr>
            ))}
          </tbody>
        </table>
        {own.length === 0 && <Empty title="None yet">For records with no booking, such as service history orders.</Empty>}
      </section>
      {bundle !== null && <ImportDialog bundle={bundle as never} forms={forms.data ?? []} onClose={() => setBundle(null)} />}
      {open && (
        <Modal
          title="New form"
          onClose={() => setOpen(false)}
          actions={
            <>
              <button onClick={() => setOpen(false)}>Cancel</button>
              <button
                className="primary"
                disabled={!f.name || !f.key || (f.type === "entry" && !f.entry_prefix)}
                onClick={() => create.mutate()}
              >
                Create
              </button>
            </>
          }
        >
          <div className="seg" role="group" aria-label="Kind of form" style={{ marginBottom: 12 }}>
            {(
              [
                ["custom", "Used in bookings"],
                ["entry", "Filled on its own"],
              ] as const
            ).map(([k, l]) => (
              <button key={k} type="button" aria-pressed={f.type === k} onClick={() => setF({ ...f, type: k })}>
                {l}
              </button>
            ))}
          </div>
          <Field
            label="Name"
            help={f.type === "custom" ? "This is what Ops pick from when they create a booking." : "What Ops see under Work → Forms."}
          >
            <input
              aria-label="Name"
              value={f.name}
              onChange={(e) => setF({ ...f, name: e.target.value, key: keyEdited ? f.key : slugKey(e.target.value) })}
            />
          </Field>
          <Field label="Key" help="Used by the API and reports. It can never change.">
            <input
              aria-label="Key"
              value={f.key}
              onChange={(e) => {
                setKeyEdited(true);
                setF({ ...f, key: e.target.value });
              }}
            />
          </Field>
          {f.type === "entry" && (
            <Field label="Entry ID prefix" help="2 to 4 capital letters. Entries are numbered SH0001, SH0002… when submitted.">
              <input
                aria-label="Entry ID prefix"
                className="mono"
                maxLength={4}
                value={f.entry_prefix}
                onChange={(e) => setF({ ...f, entry_prefix: e.target.value.toUpperCase().replace(/[^A-Z]/g, "") })}
              />
            </Field>
          )}
        </Modal>
      )}
    </>
  );
}

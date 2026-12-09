"use client";

import { Loader2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { BenchmarkBadge } from "@/components/engines";
import { Button, Field, InlineError, Modal, Select, Segmented, useToast } from "@/components/ui";
import { api } from "@/lib/api";
import { useApi, useMutation } from "@/lib/hooks";
import type { DatasetRow, TrainingJob } from "@/lib/types";

/** Training jobs, polled every 3 s while one runs. `onFinished` fires once per job that ends while the page is open. */
export function useTrainingJobs(onFinished?: (job: TrainingJob) => void) {
  const toast = useToast();
  const jobs = useApi<{ items: TrainingJob[]; training: boolean }>("/models/jobs");
  const running = jobs.data?.items.find((j) => j.status === "running");
  const training = jobs.data?.training ?? false;
  const watching = useRef<number | null>(null);
  const cb = useRef(onFinished);
  useEffect(() => {
    cb.current = onFinished;
  });

  useEffect(() => {
    if (running) watching.current = running.id;
    else if (watching.current !== null) {
      const done = jobs.data?.items.find((j) => j.id === watching.current);
      watching.current = null;
      if (done) {
        if (done.status === "failed") toast(`Training failed: ${done.error ?? "see the jobs list"}`, "crit");
        else toast(done.message ?? `Suite ${done.suite} trained`);
        cb.current?.(done);
      }
    }
    if (!training) return;
    const id = setInterval(jobs.reload, 3000);
    return () => clearInterval(id);
  }, [running, training, jobs.data, jobs.reload, toast]);

  return { jobs: jobs.data?.items ?? [], running, training, reload: jobs.reload, error: jobs.error };
}

export function JobBanner({ job }: { job: TrainingJob }) {
  return (
    <div role="status" className="mb-4 rounded-lg border border-accent/30 bg-accent-soft px-4 py-3 text-[13px]">
      <div className="flex items-start gap-3">
        <Loader2 className="mt-0.5 size-4 shrink-0 animate-spin text-accent" aria-hidden />
        <div className="min-w-0 flex-1">
          <p className="font-medium">
            Training the four-engine suite on <span className="mono">{job.dataset_key}</span> ({job.budget} budget)
          </p>
          <p className="text-ink-2">{job.stage ?? "Starting"}. You can keep working; the registry updates when it finishes.</p>
          <div className="mt-2 h-1.5 rounded-sm bg-surface" role="progressbar" aria-valuenow={Math.round(job.progress * 100)} aria-valuemin={0} aria-valuemax={100} aria-label="Training progress">
            <div className="h-1.5 rounded-sm bg-accent transition-[width]" style={{ width: `${Math.max(2, job.progress * 100)}%` }} />
          </div>
        </div>
        <span className="num text-[12px] text-ink-2">{Math.round(job.progress * 100)}%</span>
      </div>
    </div>
  );
}

/** Starts a suite training job on a chosen dataset. */
export function TrainSuiteModal({
  open,
  onClose,
  dataset,
  onStarted,
}: {
  open: boolean;
  onClose: () => void;
  dataset?: string;
  onStarted: (job: TrainingJob) => void;
}) {
  const toast = useToast();
  const m = useMutation();
  const list = useApi<{ items: DatasetRow[] }>(open ? "/datasets" : null);
  const [picked, setPicked] = useState<string | null>(null);
  const [budget, setBudget] = useState<"standard" | "fast">("standard");
  const key = picked ?? dataset ?? "public";
  const d = list.data?.items.find((x) => x.key === key);

  const start = async () => {
    const job = await m.run(() => api<TrainingJob>("/models/train", { method: "POST", body: { dataset: key, budget } }));
    if (job) {
      toast(`Training started on ${key}`);
      setPicked(null);
      onStarted(job);
      onClose();
    }
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Train the four-engine suite"
      description="Trains every candidate of the Seasonal, Trend and Product engines, the Super Model's meta-learners and the original model under one chronological protocol."
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" busy={m.busy} disabled={!d} onClick={start}>
            Start training
          </Button>
        </>
      }
    >
      <div className="space-y-4 text-[13px]">
        <Field label="Dataset">
          {(id) => (
          <Select id={id} value={key} onChange={(e) => setPicked(e.target.value)}>
            {(list.data?.items ?? []).map((x) => (
              <option key={x.key} value={x.key}>
                {x.name} ({x.kind_label})
              </option>
            ))}
          </Select>
          )}
        </Field>
        {d && (
          <p className="flex flex-wrap items-center gap-2 text-ink-2">
            <BenchmarkBadge benchmark={d.benchmark} />
            {d.deployable
              ? "Models trained on this data can serve the application's forecasts if they win on validation."
              : "Synthetic benchmark only: the models are evaluated and registered but can never serve the application's forecasts."}
          </p>
        )}
        <div>
          <p className="mb-1.5 text-[12.5px] font-medium text-ink-2">Training budget</p>
          <Segmented
            label="Training budget"
            value={budget}
            onChange={setBudget}
            options={[
              { value: "standard", label: "Standard" },
              { value: "fast", label: "Fast" },
            ]}
          />
          <p className="mt-1.5 text-[12px] text-ink-3">
            Standard samples a training anchor every 7 days; fast every 14 days with fewer series per anchor. Expect several minutes on a synthetic dataset and
            much longer on the full public dataset.
          </p>
        </div>
        <InlineError message={m.error} />
      </div>
    </Modal>
  );
}

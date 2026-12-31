import { useCallback, useState } from "react";
import type { ResearchJobOut } from "../api/types";

export interface TrackedResearchJob {
  job_id: string;
  account_id: string;
  company_name?: string;
  created_at: string;
  last_status?: string;
}

const STORAGE_KEY = "signalpilot.tracked_research_jobs.v1";

function loadTrackedJobs(): TrackedResearchJob[] {
  try {
    const raw = window.sessionStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (item): item is TrackedResearchJob =>
        Boolean(item) &&
        typeof item === "object" &&
        typeof (item as TrackedResearchJob).job_id === "string" &&
        typeof (item as TrackedResearchJob).account_id === "string"
    );
  } catch {
    return [];
  }
}

function saveTrackedJobs(jobs: TrackedResearchJob[]): void {
  try {
    window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(jobs.slice(0, 20)));
  } catch {
    // Ignore storage quota errors
  }
}

export function useTrackedResearchJobs() {
  const [jobs, setJobs] = useState<TrackedResearchJob[]>(() => loadTrackedJobs());

  const trackJob = useCallback((job: ResearchJobOut, companyName?: string) => {
    setJobs((prev) => {
      const next: TrackedResearchJob[] = [
        {
          job_id: job.job_id,
          account_id: job.account_id,
          company_name: companyName,
          created_at: job.created_at,
          last_status: job.status,
        },
        ...prev.filter((item) => item.job_id !== job.job_id),
      ].slice(0, 20);
      saveTrackedJobs(next);
      return next;
    });
  }, []);

  const removeJob = useCallback((jobId: string) => {
    setJobs((prev) => {
      const next = prev.filter((item) => item.job_id !== jobId);
      saveTrackedJobs(next);
      return next;
    });
  }, []);

  return { jobs, trackJob, removeJob };
}

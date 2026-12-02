"use client";

import { useEffect, useState } from "react";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { getJSON } from "@/lib/api";

const METRICS = ["Accuracy", "Cited-article rate", "Cost per 1,000 questions", "Mean latency"];

export default function BenchmarkPage() {
  const [apiOk, setApiOk] = useState<boolean | null>(null);

  useEffect(() => {
    getJSON("/health").then(() => setApiOk(true)).catch(() => setApiOk(false));
  }, []);

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-semibold">Benchmark</h1>
      <p className="text-sm text-muted-foreground">
        Nebius Token Factory model vs baseline on <code>eval/questions.jsonl</code>. No results yet: run{" "}
        <code>python eval/run.py</code> once the keys are in <code>.env</code>. API: {apiOk === null ? "…" : apiOk ? "up" : "down"}
      </p>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Metric</TableHead>
            <TableHead>Nebius</TableHead>
            <TableHead>Baseline</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {METRICS.map((m) => (
            <TableRow key={m}>
              <TableCell>{m}</TableCell>
              <TableCell className="text-muted-foreground">not run</TableCell>
              <TableCell className="text-muted-foreground">not run</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

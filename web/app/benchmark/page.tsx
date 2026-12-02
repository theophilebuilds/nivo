"use client";

import { useEffect, useState } from "react";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { getJSON } from "@/lib/api";

const METRICS = ["Exactitude", "Taux d'article cité", "Coût pour 1 000 questions", "Latence moyenne"];

export default function BenchmarkPage() {
  const [apiOk, setApiOk] = useState<boolean | null>(null);

  useEffect(() => {
    getJSON("/health").then(() => setApiOk(true)).catch(() => setApiOk(false));
  }, []);

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-semibold">Benchmark</h1>
      <p className="text-sm text-muted-foreground">
        Modèle ouvert servi par Nebius Token Factory contre le modèle de référence, sur les 40 questions de{" "}
        <code>eval/questions.jsonl</code>. Les résultats ne sont pas encore branchés sur cette page : ils sont produits par{" "}
        <code>python eval/run.py</code> (clés dans <code>.env</code>) et écrits dans <code>docs/eval_results.md</code>.
        API : {apiOk === null ? "…" : apiOk ? "joignable" : "injoignable"}
      </p>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Mesure</TableHead>
            <TableHead>Nebius</TableHead>
            <TableHead>Référence</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {METRICS.map((m) => (
            <TableRow key={m}>
              <TableCell>{m}</TableCell>
              <TableCell className="text-muted-foreground">non affiché</TableCell>
              <TableCell className="text-muted-foreground">non affiché</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

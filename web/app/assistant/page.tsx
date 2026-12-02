"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import { SampleBadge } from "@/components/sample-badge";
import { postJSON } from "@/lib/api";

export default function AssistantPage() {
  const [question, setQuestion] = useState("Puis-je irriguer la parcelle P1 mardi ?");
  const [answer, setAnswer] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function ask() {
    setLoading(true);
    setError(null);
    try {
      setAnswer(await postJSON("/ask", { question }));
    } catch (e) {
      setError(String(e));
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-semibold">Assistant</h1>
      <p className="text-sm text-muted-foreground">Ask what the order allows on a parcel and a day. Every answer cites its article.</p>
      <Textarea value={question} onChange={(e) => setQuestion(e.target.value)} rows={3} />
      <Button onClick={ask} disabled={loading || !question.trim()}>{loading ? "Asking…" : "Ask"}</Button>
      {error && <p className="text-sm text-destructive">API unreachable: {error}</p>}
      {answer && (
        <Card>
          <CardHeader className="flex flex-row items-center gap-3 space-y-0">
            <CardTitle className="text-base">Answer</CardTitle>
            <SampleBadge sample={answer.sample} />
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            <p>{answer.answer}</p>
            <div>
              <p className="font-medium">In force today</p>
              <p className="text-muted-foreground">
                Level {answer.in_force_today?.level} · {answer.in_force_today?.order?.title}, {answer.in_force_today?.order?.article}
              </p>
            </div>
            <div>
              <p className="font-medium">Forecast</p>
              <p className="text-muted-foreground">
                {answer.forecast?.level ?? "no forecast"} · uncertainty: {answer.forecast?.uncertainty}
              </p>
            </div>
            <div>
              <p className="font-medium">Sources</p>
              <ul className="list-disc pl-5 text-muted-foreground">
                {answer.citations?.map((c: any, i: number) => <li key={i}>{c.title}, {c.article}</li>)}
              </ul>
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}

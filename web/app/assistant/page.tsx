"use client";

import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import { SampleBadge } from "@/components/sample-badge";
import { DEMO_TODAY, postJSON } from "@/lib/api";

// The 3 demo profiles (FICTITIOUS, src/assistant/demo_profiles.json). The advisor understands the site from the question.
const PROFILES = [
  {
    id: "ferme-vonne",
    label: "EARL des Grands Champs (exploitation irrigante)",
    examples: ["Je peux lancer l'enrouleur demain matin ?", "Je voudrais remplir ma réserve pour l'hiver, c'est le moment ?"],
  },
  {
    id: "golf-clain",
    label: "Golf du Clain",
    examples: ["On pourra arroser les greens la semaine prochaine ?"],
  },
  {
    id: "usine-boivre",
    label: "Laiterie de la Boivre (site industriel)",
    examples: ["On avait prévu le grand nettoyage de la laiterie cette semaine, on peut le faire ?"],
  },
];

const VERDICT: Record<string, { label: string; variant: "default" | "secondary" | "destructive" | "outline" }> = {
  oui: { label: "Autorisé", variant: "default" },
  sous_conditions: { label: "Autorisé sous conditions", variant: "secondary" },
  non: { label: "Interdit", variant: "destructive" },
  inconnu: { label: "Je ne peux pas trancher", variant: "outline" },
};

const LEVEL: Record<string, string> = {
  aucune: "aucune restriction",
  vigilance: "vigilance",
  alerte: "alerte",
  alerte_renforcee: "alerte renforcée",
  crise: "crise",
};

const INTENT: Record<string, string> = {
  can_i: "ai-je le droit",
  plan: "comment m'organiser",
  what_changes: "qu'est-ce qui change",
  other: "autre",
  hors_sujet: "hors sujet",
};

// Same labels as src/assistant/answer.py USE_LABEL.
const USE_LABEL: Record<string, string> = {
  irrigation_agricole: "irrigation agricole",
  micro_irrigation: "irrigation au goutte-à-goutte",
  abreuvement: "abreuvement des animaux",
  prelevement_agricole_autre: "autre prélèvement agricole",
  arrosage_jardins_espaces_verts: "arrosage des jardins et espaces verts",
  golfs_terrains_sport: "arrosage des golfs et terrains de sport",
  lavage_vehicules: "lavage des véhicules",
  remplissage_piscines: "remplissage des piscines",
  nettoyage_voiries_facades: "nettoyage des voiries et façades",
  fontaines: "fontaines",
  industrie: "usage industriel",
  eau_potable: "eau potable",
  tous_prelevements: "tous les prélèvements",
  autre: "autre usage",
};

const USER_TYPE_LABEL: Record<string, string> = {
  exploitation_agricole: "exploitation agricole",
  entreprise: "entreprise",
  particulier: "particulier",
  collectivite: "collectivité",
};

const OTHER_SOURCE_LABEL: Record<string, string> = {
  reseau_public: "réseau public",
  eau_de_pluie: "eau de pluie",
  eaux_usees_traitees: "eaux usées traitées",
};

const fmtDate = (iso?: string | null) => (iso ? iso.slice(0, 10).split("-").reverse().join("/") : "?");
const pct = (p?: number | null) => (p == null ? "—" : `${Math.round(p * 100)} %`);
const lvl = (l?: string | null) => (l ? LEVEL[l] ?? l : "inconnu");

type Turn = { role: "user" | "assistant"; text?: string; data?: any };

function Understanding({ u, site }: { u: any; site?: any }) {
  if (!u) return null;
  const items: [string, string | null][] = [
    ["Site", site?.name ?? u.site_id],
    ["Usage", u.water_use ? USE_LABEL[u.water_use] ?? u.water_use : null],
    ["Type d'usager", u.user_type ? USER_TYPE_LABEL[u.user_type] ?? u.user_type : null],
    ["Ressource", u.resource === "SUP" ? "rivière (SUP)" : u.resource === "SOU" ? "nappe (SOU)" : u.resource],
    ["Autre origine de l'eau", u.other_source ? OTHER_SOURCE_LABEL[u.other_source] ?? u.other_source : null],
    ["Jour visé", fmtDate(u.day)],
    ["Intention", INTENT[u.intent] ?? u.intent],
  ];
  return (
    <div className="space-y-1">
      <p className="text-xs font-medium text-muted-foreground">Ce que le modèle a compris</p>
      <div className="flex flex-wrap gap-1.5">
        {items
          .filter(([, v]) => v)
          .map(([k, v]) => (
            <Badge key={k} variant="outline" className="h-auto whitespace-normal">
              {k} : {v}
            </Badge>
          ))}
      </div>
    </div>
  );
}

function InForce({ a }: { a: any }) {
  const t = a.in_force_today;
  const d = a.in_force_asked_day;
  if (!t) return null;
  const order = (b: any) =>
    b?.order ? (
      <>
        arrêté{" "}
        <a className="underline underline-offset-2" href={b.order.pdf} target="_blank" rel="noreferrer">
          {b.order.numero}
        </a>{" "}
        depuis le {fmtDate(b.order.date_debut)}
        {b.order.date_fin ? ` jusqu'au ${fmtDate(b.order.date_fin)}` : ""}
      </>
    ) : (
      "aucun arrêté de restriction (VigiEau 2022)"
    );
  return (
    <Card size="sm" className="bg-muted/60">
      <CardContent className="space-y-1.5 text-sm">
        <Badge variant="secondary">En vigueur</Badge>
        <p>
          <span className="font-medium">Aujourd&apos;hui ({fmtDate(a.day)}) : {lvl(t.level)}</span> — {order(t)}
        </p>
        {t.order?.article && <p className="text-xs text-muted-foreground">{t.order.article}</p>}
        {d && (
          <p>
            <span className="font-medium">
              Le {fmtDate(d.day)} : {lvl(d.level)}
            </span>{" "}
            — {order(d)} (déjà publié)
          </p>
        )}
        <p className="text-xs text-muted-foreground">
          Zone {a.zone?.name} ({a.zone?.code}, {a.zone?.type_label}) · source {t.source ?? "VigiEau"}, données du{" "}
          {fmtDate(t.data_date)}
        </p>
      </CardContent>
    </Card>
  );
}

function Forecast({ f }: { f: any }) {
  if (!f) return null;
  return (
    <Card size="sm" className="border-l-2 border-l-primary/60 bg-primary/5">
      <CardContent className="space-y-1.5 text-sm">
        <div className="flex flex-wrap items-center gap-2">
          <Badge>Prévision Nivo</Badge>
          <span className="text-xs text-muted-foreground">notre modèle, pas une décision du préfet</span>
        </div>
        {f.available ? (
          <>
            <ul className="space-y-0.5">
              {(f.horizons ?? []).map((h: any) => (
                <li key={h.horizon_days}>
                  {h.available ? (
                    <>
                      <span className="font-medium">
                        +{h.horizon_days} j ({fmtDate(h.date)}) : {lvl(h.level)}
                      </span>{" "}
                      <span className="text-muted-foreground">
                        · P(≥ alerte) {pct(h.p_ge_alerte)} · P(crise) {h.p_ge_crise == null ? "pas de seuil" : pct(h.p_ge_crise)}
                      </span>
                    </>
                  ) : (
                    <span className="text-muted-foreground">+{h.horizon_days} j : non disponible</span>
                  )}
                </li>
              ))}
            </ul>
            <p className="text-xs text-muted-foreground">Incertitude : {f.uncertainty_note ?? f.uncertainty}</p>
            <p className="text-xs text-muted-foreground">
              Émise le {fmtDate(f.issued_on)}, mesures du {fmtDate(f.data_date)}
            </p>
          </>
        ) : (
          <p className="text-muted-foreground">Pas de prévision disponible : {f.uncertainty ?? "donnée manquante"}</p>
        )}
      </CardContent>
    </Card>
  );
}

// A plan step cites rule ids: show the article (short label) of the cited row, the rule id stays in the tooltip.
function articleOf(id: string, citations: any[]) {
  const c = citations?.find((x) => x.rule_id === id);
  const a = c?.article_label ?? c?.article;
  if (!a) return id;
  return String(a).startsWith("Annexe") ? a : `art. ${a}`;
}

function Plan({ plan, citations }: { plan: any[]; citations: any[] }) {
  if (!plan?.length) return null;
  return (
    <div className="space-y-1.5">
      <p className="font-medium">Plan pour les prochaines semaines</p>
      <ol className="space-y-2">
        {plan.map((s, i) => (
          <li key={i} className="rounded-lg border p-2.5">
            <p>
              <span className="font-medium">
                {i + 1}. {s.when}
              </span>{" "}
              — {s.action}
            </p>
            <p className="text-xs text-muted-foreground">{s.why}</p>
            <div className="mt-1 flex flex-wrap gap-1">
              {Array.from(
                (s.cites as string[]).reduce((m, c) => {
                  const label = c === "forecast" ? "prévision (incertaine)" : articleOf(c, citations);
                  m.set(label, [...(m.get(label) ?? []), c]);
                  return m;
                }, new Map<string, string[]>()),
              ).map(([label, ids]) => (
                <Badge key={label} variant={ids.includes("forecast") ? "default" : "outline"} title={ids.join(", ")}>
                  {label}
                </Badge>
              ))}
            </div>
          </li>
        ))}
      </ol>
    </div>
  );
}

function Sources({ citations }: { citations: any[] }) {
  if (!citations?.length) return null;
  return (
    <details className="text-sm">
      <summary className="cursor-pointer font-medium">Sources ({citations.length} lignes d&apos;arrêtés citées)</summary>
      <ul className="mt-1.5 space-y-1.5 text-xs text-muted-foreground">
        {citations.map((c, i) => (
          <li key={i}>
            <span className="text-foreground">{c.rule_id ?? "arrêté"}</span> · {c.title}
            {c.article_label ?? c.article
              ? `, ${String(c.article_label ?? c.article).startsWith("Annexe") ? "" : "art. "}${c.article_label ?? c.article}`
              : ""}
            {c.page ? `, p. ${c.page}` : ""}
            {c.season ? ` · ${c.season}` : ""}
            {c.scope ? ` · ${c.scope}` : ""}
            {c.extraction_method === "vision" ? " · lu sur un scan par un modèle de vision" : ""}
            {c.pdf && (
              <>
                {" · "}
                <a className="underline underline-offset-2" href={c.pdf} target="_blank" rel="noreferrer">
                  PDF
                </a>
              </>
            )}
          </li>
        ))}
      </ul>
    </details>
  );
}

function Verification({ a }: { a: any }) {
  const v = a.verification;
  if (!v) return null;
  const ok = (b?: boolean) => (b === false ? "non" : "oui");
  const path: Record<string, string> = {
    model: "réponse du modèle vérifiée",
    fallback: "réponse du modèle rejetée : résumé déterministe",
    deterministic: "réponse déterministe (sans modèle)",
    clarification: "question de précision",
    script: "résumé déterministe (sans modèle)",
  };
  return (
    <p className="text-xs text-muted-foreground">
      Vérification par le code : {path[v.path] ?? v.path} · citations valides {ok(v.citations_ok)} · chiffres présents
      dans les faits {ok(v.numbers_ok)} · relances {v.retries ?? 0}
      {v.problems?.length ? ` · ${v.problems.join(" ; ")}` : ""} — {a.model ?? "pas de modèle"}, {a.tokens?.total ?? 0}{" "}
      jetons, {a.latency_ms} ms
    </p>
  );
}

function AssistantTurn({ a }: { a: any }) {
  if (a.status === "clarification") {
    return (
      <Card size="sm">
        <CardContent className="space-y-2 text-sm">
          <Badge variant="outline">Question de précision</Badge>
          <p>{a.clarification_question}</p>
          <Understanding u={a.understanding} />
          <Verification a={a} />
        </CardContent>
      </Card>
    );
  }
  const v = VERDICT[a.allowed] ?? VERDICT.inconnu;
  return (
    <Card size="sm">
      <CardContent className="space-y-3 text-sm">
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant={v.variant}>{v.label}</Badge>
          {a.understanding?.day && (
            <span className="text-xs text-muted-foreground">pour le {fmtDate(a.understanding.day)}</span>
          )}
          <SampleBadge sample={a.sample} />
        </div>
        <p className="whitespace-pre-line">{a.answer}</p>
        {a.notes?.map((n: string, i: number) => (
          <p key={i} className="text-xs text-muted-foreground">
            {n}
          </p>
        ))}
        <Understanding u={a.understanding} site={a.site} />
        <div className="grid gap-3 md:grid-cols-2">
          <InForce a={a} />
          <Forecast f={a.forecast} />
        </div>
        <Plan plan={a.plan} citations={a.citations} />
        <Sources citations={a.citations} />
        <Verification a={a} />
      </CardContent>
    </Card>
  );
}

export default function AssistantPage() {
  const [profileId, setProfileId] = useState(PROFILES[0].id);
  const [day, setDay] = useState(DEMO_TODAY);
  const [question, setQuestion] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const profile = PROFILES.find((p) => p.id === profileId) ?? PROFILES[0];
  const pending = turns.length > 0 && turns[turns.length - 1].data?.status === "clarification";

  function reset(nextProfile?: string) {
    if (nextProfile) setProfileId(nextProfile);
    setTurns([]);
    setConversationId(null);
    setError(null);
  }

  async function ask() {
    const q = question.trim();
    if (!q) return;
    setLoading(true);
    setError(null);
    setTurns((t) => [...t, { role: "user", text: q }]);
    setQuestion("");
    try {
      const a = await postJSON("/ask", { question: q, profile_id: profileId, day, conversation_id: conversationId });
      setConversationId(a.conversation_id);
      setTurns((t) => [...t, { role: "assistant", data: a }]);
    } catch (e) {
      setError(String(e));
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-semibold">Assistant</h1>
      <p className="text-sm text-muted-foreground">
        Posez votre question comme vous l&apos;écririez sur WhatsApp. Le modèle comprend votre situation (ou pose une
        question de précision), notre code rassemble les règles en vigueur et la prévision, le modèle raisonne dessus,
        puis le code vérifie chaque citation et chaque chiffre.
      </p>
      <div className="flex flex-wrap items-end gap-3">
        <label className="space-y-1 text-sm">
          <span className="block text-xs text-muted-foreground">Profil de démo (fictif)</span>
          <select
            className="h-9 max-w-full rounded-md border bg-background px-2 text-sm"
            value={profileId}
            onChange={(e) => reset(e.target.value)}
          >
            {PROFILES.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label}
              </option>
            ))}
          </select>
        </label>
        <label className="space-y-1 text-sm">
          <span className="block text-xs text-muted-foreground">« Aujourd&apos;hui » (rejeu 2022)</span>
          <input
            type="date"
            className="h-9 rounded-md border bg-background px-2 text-sm"
            min="2022-01-01"
            max="2022-12-31"
            value={day}
            onChange={(e) => {
              setDay(e.target.value || DEMO_TODAY);
              reset();
            }}
          />
        </label>
        {turns.length > 0 && (
          <Button variant="outline" onClick={() => reset()}>
            Nouvelle conversation
          </Button>
        )}
      </div>

      <div className="space-y-3">
        {turns.map((t, i) =>
          t.role === "user" ? (
            <div key={i} className="ml-auto w-fit max-w-[85%] rounded-xl bg-primary px-3 py-2 text-sm text-primary-foreground">
              {t.text}
            </div>
          ) : (
            <AssistantTurn key={i} a={t.data} />
          ),
        )}
        {loading && <p className="text-sm text-muted-foreground">Le conseiller réfléchit…</p>}
        {error && <p className="text-sm text-destructive">API injoignable : {error}</p>}
      </div>

      <div className="space-y-2">
        {turns.length === 0 && (
          <div className="flex flex-wrap gap-2">
            {profile.examples.map((ex) => (
              <Button key={ex} variant="outline" size="sm" className="h-auto whitespace-normal text-left" onClick={() => setQuestion(ex)}>
                {ex}
              </Button>
            ))}
          </div>
        )}
        <Textarea
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          rows={3}
          placeholder={pending ? "Votre réponse à la question de précision…" : "Votre question…"}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              ask();
            }
          }}
        />
        <Button onClick={ask} disabled={loading || !question.trim()}>
          {loading ? "Envoi…" : pending ? "Répondre" : "Envoyer"}
        </Button>
      </div>
    </div>
  );
}

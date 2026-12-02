"use client";

// "My profile" and the Settings dialog: Account (which demo business to view: Farm / Golf; switching changes the whole
// screen) and Info (the business's address and activity, from GET /demo/clock). Both businesses are FICTITIOUS; the
// farm's parcels are real public RPG 2022 parcels. No real accounts, no data-protection page (not asked).
import { useEffect, useState } from "react";
import { FileText, Flag, User, Wheat, X } from "lucide-react";
import { getJSON } from "@/lib/api";

export const DEMO_BUSINESSES = [
  { id: "ferme-vonne", title: "Farm", sub: "Agricultural business", Icon: Wheat },
  { id: "golf-clain", title: "Golf", sub: "Golf course", Icon: Flag },
];

export function ProfileButton({ onClick }: { onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} className="flex items-center gap-[9px] text-[15px] leading-[20px] text-[var(--h-text)] hover:opacity-80">
      <User className="h-[22px] w-[22px] text-[var(--h-text-2)]" strokeWidth={1.5} />
      My profile
    </button>
  );
}

const SRC: Record<string, string> = { nappe: "borehole (groundwater)", riviere: "river pumping (surface water)" };

export function ProfileDialog({
  open,
  onClose,
  profileId,
  onChoose,
}: {
  open: boolean;
  onClose: () => void;
  profileId: string;
  onChoose: (id: string) => void;
}) {
  const [tab, setTab] = useState<"account" | "info">("account");
  const [card, setCard] = useState<any>(null);
  useEffect(() => {
    if (!open) return;
    getJSON(`/demo/clock?profile_id=${profileId}`)
      .then((r) => setCard(r.profile))
      .catch(() => setCard(null));
  }, [open, profileId]);
  useEffect(() => {
    if (!open) return;
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [open, onClose]);
  if (!open) return null;

  const item = (id: "account" | "info", label: string, Icon: any) => (
    <button
      type="button"
      onClick={() => setTab(id)}
      className={`flex h-[41px] w-full items-center gap-[11px] rounded-[8px] pl-[14px] text-[14.5px] ${
        tab === id ? "bg-[#23262d] text-[var(--h-text)]" : "text-[#a4aab4] hover:text-[var(--h-text)]"
      }`}
    >
      <Icon className="h-[16px] w-[16px]" strokeWidth={1.6} />
      {label}
    </button>
  );

  return (
    <div className="fixed inset-0 z-[2000] flex items-center justify-center bg-black/55" onClick={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Settings"
        onClick={(e) => e.stopPropagation()}
        className="relative flex h-[472px] w-[840px] overflow-hidden rounded-[12px] border border-[#202328] bg-[#101113] text-[var(--h-text)]"
      >
        <button type="button" aria-label="Close" onClick={onClose} className="absolute right-[27px] top-[23px] text-[#929aa8] hover:text-white">
          <X className="h-[18px] w-[18px]" strokeWidth={1.75} />
        </button>
        <nav className="my-[24px] w-[204px] shrink-0 border-r border-[#2b2e35] px-[16px]">
          <p className="pl-[8px] pt-[4px] text-[20px] leading-[26px]">Settings</p>
          <div className="mt-[35px] space-y-[11px] pt-[1px]">
            {item("account", "Account", User)}
            {item("info", "Info", FileText)}
          </div>
        </nav>
        <div className="flex-1 pl-[40px] pr-[43px] pt-[34px]">
          {tab === "account" ? (
            <>
              <h2 className="text-[26.5px] leading-[34px]">Account</h2>
              <p className="mt-[10px] text-[14px] text-[#9aa1ac]">Choose the business you want to view.</p>
              <p className="mt-[37px] text-[13px] font-medium text-[#c9ced6]">Active business</p>
              <div role="radiogroup" className="mt-[12px] space-y-[15px]">
                {DEMO_BUSINESSES.map((b) => {
                  const on = b.id === profileId;
                  return (
                    <button
                      key={b.id}
                      type="button"
                      role="radio"
                      aria-checked={on}
                      onClick={() => onChoose(b.id)}
                      className={`flex h-[74px] w-full items-center rounded-[8px] border pl-[15px] pr-[18px] text-left ${
                        on ? "border-[#424a57] bg-[#1b1f27]" : "border-[#1f2329] bg-[#131519] hover:border-[#2c323b]"
                      }`}
                    >
                      <span className="flex h-[36px] w-[36px] items-center justify-center rounded-[7px] bg-[#2a303b] text-[#d6dfcd]">
                        <b.Icon className="h-[18px] w-[18px]" strokeWidth={1.6} />
                      </span>
                      <span className="ml-[16px] flex-1">
                        <span className="block text-[16px] leading-[20px]">{b.title}</span>
                        <span className="mt-[4px] block text-[12.5px] leading-[16px] text-[#9aa1ac]">{b.sub}</span>
                      </span>
                      <span
                        className={`flex h-[18px] w-[18px] items-center justify-center rounded-full border-[1.5px] ${on ? "border-[#a5acb7]" : "border-[#424a57]"}`}
                      >
                        {on && <span className="h-[8px] w-[8px] rounded-full bg-[#dce3ec]" />}
                      </span>
                    </button>
                  );
                })}
              </div>
              <p className="mt-[29px] text-[13px] text-[#9aa1ac]">Your map and updates follow the selected business.</p>
            </>
          ) : (
            <>
              <h2 className="text-[26.5px] leading-[34px]">Info</h2>
              <p className="mt-[9px] text-[14px] text-[#9aa1ac]">{card?.name_en ?? "…"}</p>
              <dl className="mt-[22px] space-y-[12px] text-[14px]">
                <div>
                  <dt className="text-[12px] uppercase tracking-[0.04em] text-[#7d8490]">Address</dt>
                  <dd className="mt-[4px]">{card?.address ?? "Fictitious business: no address (demo)"}</dd>
                </div>
                <div>
                  <dt className="text-[12px] uppercase tracking-[0.04em] text-[#7d8490]">Activity</dt>
                  <dd className="mt-[4px]">{card?.activity ?? card?.kind_en ?? "…"}</dd>
                </div>
                <div>
                  <dt className="text-[12px] uppercase tracking-[0.04em] text-[#7d8490]">Sites</dt>
                  <dd className="mt-[4px] space-y-[2px] text-[12.5px] leading-[17px] text-[#c9ced6]">
                    {(card?.sites ?? []).map((s: any) => (
                      <p key={s.parcel_id}>
                        {s.name}
                        {s.surface_ha ? ` · ${s.crop_en} · ${s.surface_ha} ha · ${s.commune}` : ""} · {SRC[s.water_source] ?? s.water_source}
                        {s.rpg_id ? <span className="text-[#7d8490]"> · RPG {s.rpg_id}</span> : null}
                      </p>
                    ))}
                  </dd>
                </div>
              </dl>
              <p className="mt-[16px] text-[12px] leading-[16px] text-[#7d8490]">
                {card?.rpg_note ??
                  (card?.sites?.some((s: any) => s.rpg_id)
                    ? "Fictitious business on real public parcels: the parcels are from the 2022 RPG (IGN, public and anonymous register), never tied to a real farmer; the farm, its name and the parcel names are invented."
                    : "Fictitious business: name and site invented for the demo.")}
              </p>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

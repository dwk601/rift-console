import { Tooltip, TooltipContent, TooltipTrigger } from "@ui-sdk/solid/tooltip";
import "./evidence-badge.css";

export type EvidenceSample = {
  numerator: number;
  denominator: number;
  unit: string;
  sampleSize: "numerator" | "denominator";
};

const labels = { solid: "Solid", thin: "Thin", oneOff: "One-off", missing: "Not measured" };

export function EvidenceBadge(props: { label: string; source: string; sample: EvidenceSample | null; showLabel?: boolean }) {
  const tier = () => {
    const sample = props.sample;
    if (!sample || sample.denominator <= 0) return "missing";
    const size = sample[sample.sampleSize];
    return size >= 20 ? "solid" : size >= 5 ? "thin" : size > 0 ? "oneOff" : "missing";
  };
  const details = () => {
    const sample = props.sample;
    const count = sample && sample.denominator > 0 ? `${sample.numerator} of ${sample.denominator} ${sample.unit}. ` : "";
    return `${tier() === "missing" ? "Not measured. " : ""}${count}Source: ${props.source}`;
  };

  const label = () => `${labels[tier()]}: ${props.label}`;
  return (
    <Tooltip type="description" toggleable delay={200} closeDelay={160}>
      <TooltipTrigger class="evidence-badge" data-tier={tier()} aria-label={label()}>
        {props.showLabel ? label() : labels[tier()]}
      </TooltipTrigger>
      <TooltipContent class="evidence-badge-tip" side="bottom" align="start" collisionPadding={12}>
        {details()}
      </TooltipContent>
    </Tooltip>
  );
}

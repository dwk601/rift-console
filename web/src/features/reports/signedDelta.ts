type DeltaSign = -1 | 0 | 1;

interface SignedDelta {
  text: string;
  sign: DeltaSign;
}

export function signedDeltaFormat(maximumFractionDigits: number): (value: number) => SignedDelta {
  const format = new Intl.NumberFormat("en", { signDisplay: "exceptZero", maximumFractionDigits });
  return (value) => {
    const parts = format.formatToParts(value);
    return { text: parts.map((part) => part.value).join(""), sign: printedSign(parts) };
  };
}

function printedSign(parts: Intl.NumberFormatPart[]): DeltaSign {
  if (parts.some((part) => part.type === "minusSign")) return -1;
  return parts.some((part) => part.type === "plusSign") ? 1 : 0;
}

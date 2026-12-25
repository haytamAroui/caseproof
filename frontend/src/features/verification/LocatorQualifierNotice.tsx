import type { DiscoveryLocatorQualifier } from "./legalDiscoveryContract";

export function LocatorQualifierNotice({
  msg,
  qualifier,
}: {
  msg: (fr: string, nl: string, en: string) => string;
  qualifier: DiscoveryLocatorQualifier;
}) {
  return (
    <p role="note" data-qualifier-status={qualifier.status}>
      <strong>
        {msg(
          "Subdivision citée · non examinée",
          "Geciteerd onderdeel · niet onderzocht",
          "Cited subdivision · not examined",
        )}
      </strong>
      {" · "}
      {msg(
        "La recherche porte uniquement sur l’identité de l’article.",
        "De zoekopdracht betreft alleen de identiteit van het artikel.",
        "The lookup concerns the article identity only.",
      )}
    </p>
  );
}

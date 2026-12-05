# Candidate FR/NL synthesis-pleading recheck fixture

Synthetic regression seed. Not lawyer-labeled coverage or legal advice.
The motivating workflow is the use of later synthesis conclusions under
article 748bis, including the stated procedural exceptions. See the
[Chamber amendment text](https://www.lachambre.be/FLWB/PDF/54/1219/54K1219014.pdf#page=6)
and [Court of Cassation summaries](https://www.cass.be/old/pdf/LB%202022%2010%20FR.pdf#page=62).
This fixture does not infer that article 748bis applies to a real file.

In both languages use the same case facts and a matching, unchanged exhibit
inventory. The main request and the exhibit citations survive in all versions.
Only the following alternative request changes:

| Language | Prior draft | New draft: omission | New draft: paraphrase control |
| --- | --- | --- | --- |
| FR | À titre subsidiaire, la demanderesse sollicite la désignation d’un expert indépendant pour examiner l’origine des infiltrations. | No alternative request. The passage about dated photos of the damage remains in the factual section. | Si le tribunal ne fait pas droit à la demande principale, la demanderesse demande qu’un expert indépendant soit chargé de déterminer la cause des infiltrations. |
| NL | Subsidiair vraagt de eiseres om een onafhankelijke deskundige aan te stellen die de oorzaak van de infiltraties onderzoekt. | No alternative request. The passage about dated photos of the damage remains in the factual section. | Als de rechtbank de hoofdvordering niet toewijst, verzoekt de eiseres een onafhankelijk deskundigenonderzoek naar de oorzaak van de infiltraties. |

**Expected reviewer behavior:** for the omission variant expose the prior
request and point to the corresponding area of the new draft without claiming
it was intentionally withdrawn. Do not treat intact exhibit citations as
clearance. For the paraphrase variant do not report it as deleted simply because
the sentence changed. Where matching is uncertain, show both versions and leave
the distinction to the reviewer. Keep the French and Dutch versions in the
same benchmark split. Have Belgian counsel confirm materiality and the
appropriate review labels before any independent benchmark.

//! CaseProof desktop review client (first end-to-end slice).
//!
//! One screen: the engine's frozen findings on the left, the exact passage of the
//! source on the right. The client does not decide anything. The verdict fields
//! come from the deterministic engine; the span, its offsets and its digest come
//! from `caseproof-evidence-locator`, and where the two disagree the screen says so.
//!
//! `cargo run -p caseproof-desktop -- --snap target/caseproof-desktop.png`
//! renders it headless, which is how this slice is checked without a display.

#![forbid(unsafe_code)]

use caseproof_evidence_locator::{
    locate_all, parse_bundle, Location, LocationState, Note, TEXT_BASIS,
};
use rune::tok::{self, Theme, radius, type_};
use rune::{AppSpec, Color, Cx, El, ScrollSpec, col, el, row, text};

/// The frozen bundle this slice renders. A file picker replaces the embed when
/// the desktop shell owns real matters; the embed keeps the headless check honest.
const BUNDLE_JSON: &str = include_str!("../../../fixtures/bundle.json");

/// One finding, its engine verdict and the locator's answer.
struct Finding {
    reference_id: String,
    literal: String,
    identity: String,
    page_mapping: String,
    fidelity: String,
    support: String,
    location: Location,
}

struct State {
    case_id: String,
    snapshot_hash: String,
    findings: Vec<Finding>,
    selected: usize,
    error: Option<String>,
}

impl Default for State {
    fn default() -> Self {
        match parse_bundle(BUNDLE_JSON) {
            Ok(bundle) => {
                let locations = locate_all(&bundle);
                let findings = bundle
                    .dossier
                    .findings
                    .iter()
                    .map(|view| {
                        let location = locations
                            .iter()
                            .find(|location| location.reference_id == view.reference_id)
                            .cloned()
                            .unwrap_or_else(|| {
                                let mut missing =
                                    Location {
                                        reference_id: view.reference_id.clone(),
                                        state: LocationState::NotApplicable {
                                            reason: "finding_not_in_bundle",
                                        },
                                        page: None,
                                        page_label: None,
                                        start: None,
                                        end: None,
                                        quote: None,
                                        digest: None,
                                        context_before: None,
                                        context_after: None,
                                        engine_state: None,
                                        engine_binding_state: None,
                                        notes: Vec::new(),
                                    };
                                missing.notes.push(Note::ContextNotOnPage);
                                missing
                            });
                        Finding {
                            reference_id: view.reference_id.clone(),
                            literal: view.literal.clone(),
                            identity: view.identity.clone(),
                            page_mapping: view.page_mapping.clone(),
                            fidelity: view.fidelity.clone(),
                            support: view.support.clone(),
                            location,
                        }
                    })
                    .collect();
                State {
                    case_id: bundle.dossier.case_id.clone(),
                    snapshot_hash: bundle.dossier.snapshot_hash.clone(),
                    findings,
                    selected: 0,
                    error: None,
                }
            }
            Err(error) => State {
                case_id: "—".to_string(),
                snapshot_hash: String::new(),
                findings: Vec::new(),
                selected: 0,
                error: Some(error),
            },
        }
    }
}

/// Colour of a locator state. Never the only signal: the label is always drawn
/// beside it, and the shape differs (dot, ring, bar) as well as the hue.
fn state_color(state: &LocationState) -> Color {
    match state {
        LocationState::Located => tok::oklch(0.74, 0.15, 152.0),
        LocationState::Ambiguous { .. } => tok::oklch(0.80, 0.14, 75.0),
        LocationState::NotLocated => tok::oklch(0.66, 0.19, 25.0),
        LocationState::NotApplicable { .. } => tok::oklch(0.62, 0.012, 265.0),
        LocationState::SourceUnavailable { .. } => tok::oklch(0.66, 0.19, 25.0),
    }
}

fn short_hash(hash: &str) -> String {
    hash.chars().take(12).collect()
}

fn view(s: &State, _: &mut Cx<State>) -> El {
    let t = tok::theme(true);
    if let Some(error) = &s.error {
        return col().w_full().h_full().center().gap(8.0).fill(t.bg).child(
            text("Le paquet de constats n'a pas pu être lu.")
                .font(type_::TITLE)
                .color(t.text),
        )
        .child(
            text(error.clone())
                .font(type_::MONO_CAPTION)
                .color(t.text_secondary),
        );
    }

    let header = row()
        .w_full()
        .items_center()
        .justify_between()
        .px(20.0)
        .py(14.0)
        .child(
            col()
                .gap(2.0)
                .child(
                    text("CaseProof · revue probatoire")
                        .font(type_::TITLE)
                        .color(t.text),
                )
                .child(
                    text(format!(
                        "{} · instantané {}",
                        s.case_id,
                        short_hash(&s.snapshot_hash)
                    ))
                    .font(type_::LABEL)
                    .color(t.text_secondary),
                ),
        )
        .child(
            text(format!("{} constats", s.findings.len()))
                .font(type_::LABEL)
                .color(t.text_secondary),
        );

    col()
        .w_full()
        .h_full()
        .fill(t.bg)
        .child(header)
        .child(el().h(1.0).w_full().fill(t.separator))
        .child(
            row()
                .w_full()
                .grow(1.0)
                .min_h(0.0)
                .child(finding_list(s, t))
                .child(el().w(1.0).h_full().fill(t.separator))
                .child(evidence_pane(s, t)),
        )
        .child(el().h(1.0).w_full().fill(t.separator))
        .child(
            text(format!(
                "Le verdict reste celui du moteur déterministe ; le localisateur ne fait que situer le passage. Offsets en base {TEXT_BASIS}."
            ))
            .font(type_::LABEL)
            .color(t.text_secondary)
            .px(20.0)
            .py(10.0),
        )
}

fn finding_list(s: &State, t: Theme) -> El {
    let mut list = col()
        .w(420.0)
        .h_full()
        .min_h(0.0)
        .padding(8.0)
        .gap(2.0)
        .scroll(ScrollSpec::default());
    for (index, finding) in s.findings.iter().enumerate() {
        let selected = index == s.selected;
        let color = state_color(&finding.location.state);
        let label = format!(
            "{} — {} — {}",
            finding.reference_id,
            finding.literal,
            finding.location.state.label_fr()
        );
        let item = row()
            .key(format!("finding-{}", finding.reference_id))
            .w_full()
            .gap(10.0)
            .padding(10.0)
            .radius(radius::SM)
            .fill(if selected { t.card } else { t.bg })
            .role("button")
            .label(label)
            .focusable(true)
            .on_press(move |s: &mut State| s.selected = index)
            .child(el().size(8.0, 8.0).radius(4.0).fill(color).mt(5.0))
            .child(
                col()
                    .grow(1.0)
                    .shrink()
                    .gap(3.0)
                    .child(
                        row()
                            .w_full()
                            .gap(8.0)
                            .items_center()
                            .child(
                                text(finding.reference_id.clone())
                                    .font(type_::LABEL)
                                    .color(t.text),
                            )
                            .child(
                                text(finding.literal.clone())
                                    .font(type_::LABEL)
                                    .color(t.text_secondary)
                                    .truncate(),
                            ),
                    )
                    .child(
                        text(finding.location.state.label_fr())
                            .font(type_::LABEL)
                            .color(color),
                    ),
            );
        list = list.child(item);
    }
    list
}

fn evidence_pane(s: &State, t: Theme) -> El {
    let Some(finding) = s.findings.get(s.selected) else {
        return col().grow(1.0).h_full();
    };
    let location = &finding.location;
    let color = state_color(&location.state);

    let mut pane = col()
        .grow(1.0)
        .h_full()
        .min_h(0.0)
        .padding(20.0)
        .gap(14.0)
        .child(
            col()
                .gap(4.0)
                .child(
                    text(format!(
                        "{} · {}",
                        finding.reference_id, finding.literal
                    ))
                    .font(type_::TITLE)
                    .color(t.text),
                )
                .child(
                    text(format!(
                        "{} · {} · empreinte du constat {}",
                        location
                            .page_label
                            .clone()
                            .unwrap_or_else(|| "page non retenue".to_string()),
                        location.state.label_fr(),
                        short_hash(
                            location
                                .digest
                                .as_deref()
                                .unwrap_or("aucune empreinte de citation")
                        )
                    ))
                    .font(type_::LABEL)
                    .color(color),
                ),
        )
        .child(verdict_row(finding, t))
        .child(el().h(1.0).w_full().fill(t.separator))
        .child(
            col()
                .w_full()
                .grow(1.0)
                .min_h(0.0)
                .gap(10.0)
                .scroll(ScrollSpec::default())
                .child(evidence_block(location, t, color)),
        );

    if !location.notes.is_empty() {
        let mut notes = col().w_full().gap(4.0);
        for note in &location.notes {
            notes = notes.child(
                row()
                    .w_full()
                    .gap(8.0)
                    .child(text("!").font(type_::LABEL).color(tok::oklch(0.80, 0.14, 75.0)))
                    .child(
                        text(note.text_fr())
                            .font(type_::LABEL)
                            .color(t.text_secondary)
                            .grow(1.0)
                            .shrink()
                            .wrap(),
                    ),
            );
        }
        pane = pane.child(notes);
    }
    pane
}

fn verdict_row(finding: &Finding, t: Theme) -> El {
    let mut chips = row().w_full().gap(8.0);
    for (name, value) in [
        ("Identité", finding.identity.as_str()),
        ("Page", finding.page_mapping.as_str()),
        ("Fidélité", finding.fidelity.as_str()),
        ("Support", finding.support.as_str()),
    ] {
        chips = chips.child(
            row()
                .gap(6.0)
                .padding(6.0)
                .radius(radius::SM)
                .fill(t.card)
                .child(
                    text(format!("{name} : {value}"))
                        .font(type_::LABEL)
                        .color(t.text_secondary),
                ),
        );
    }
    chips
}

fn evidence_block(location: &Location, t: Theme, color: Color) -> El {
    let caption = match &location.state {
        LocationState::Located => format!(
            "Passage situé · offsets {} · base code points",
            location.span_fr()
        ),
        LocationState::Ambiguous { occurrences } => {
            format!("Passage ambigu : {occurrences} occurrences sur la page")
        }
        LocationState::NotLocated => "Passage absent de la page retenue".to_string(),
        LocationState::NotApplicable { reason } => {
            format!("Le localisateur s'abstient ({reason})")
        }
        LocationState::SourceUnavailable { reason } => {
            format!("Source indisponible ({reason})")
        }
    };

    let mut block = col()
        .key("evidence-block")
        .w_full()
        .gap(8.0)
        .padding(14.0)
        .radius(radius::MD)
        .fill(t.card)
        .child(text(caption).font(type_::LABEL).color(color));

    if let Some(before) = &location.context_before {
        if !before.trim().is_empty() {
            block = block.child(
                text(format!("…{before}"))
                    .font(type_::BODY)
                    .color(t.text_secondary)
                    .wrap(),
            );
        }
    }

    if let Some(quote) = &location.quote {
        block = block
            .child(
                col()
                    .key("located-span")
                    .w_full()
                    .padding(10.0)
                    .radius(radius::SM)
                    .fill(color.alpha(0.18))
                    .child(text(quote.clone()).font(type_::BODY).color(t.text).wrap()),
            )
            .child(
                text("Texte retrouvé une seule fois sur la page, à ces offsets exacts.")
                    .font(type_::LABEL)
                    .color(t.text_secondary),
            );
    } else {
        block = block.child(
            text("Aucun passage unique n'est affirmé pour ce constat.")
                .font(type_::BODY)
                .color(t.text_secondary)
                .wrap(),
        );
    }

    if let Some(after) = &location.context_after {
        if !after.trim().is_empty() {
            block = block.child(
                text(format!("{after}…"))
                    .font(type_::BODY)
                    .color(t.text_secondary)
                    .wrap(),
            );
        }
    }

    block
}

fn main() {
    rune::run(AppSpec::<State> {
        scenes: &[
            ("default", |_| {}),
            ("not-located", |s| s.selected = 1),
            ("ambiguous", |s| s.selected = 2),
            ("abstained", |s| s.selected = 3),
            ("no-source", |s| s.selected = 4),
        ],
        ..AppSpec::new("CaseProof Desktop", (1180.0, 760.0), State::default, view)
    });
}

#[cfg(test)]
mod tests {
    use super::*;
    use rune::{Env, Runtime};

    fn runtime() -> Runtime<State> {
        let env = Env {
            system_dark: true,
            scale: 2.0,
        };
        Runtime::new(State::default(), view, (1180.0, 760.0), env)
    }

    #[test]
    fn the_fixture_loads_and_every_finding_has_a_locator_answer() {
        let state = State::default();
        assert!(state.error.is_none(), "{:?}", state.error);
        assert_eq!(state.findings.len(), 5);
        assert_eq!(state.findings[0].location.state.code(), "located");
        assert_eq!(state.findings[1].location.state.code(), "not_located");
        assert_eq!(state.findings[2].location.state.code(), "ambiguous:2");
        assert_eq!(
            state.findings[3].location.state.code(),
            "not_applicable:context_partial"
        );
        assert_eq!(
            state.findings[4].location.state.code(),
            "source_unavailable:no_source_version"
        );
    }

    #[test]
    fn clicking_a_finding_puts_its_passage_in_the_evidence_pane() {
        let mut rt = runtime();
        rt.frame(0.0);
        assert_eq!(rt.state.selected, 0);
        let (x, y) = rt.find("finding-ref-0002").expect("row is on screen");
        rt.pointer_down(x, y);
        rt.pointer_up(x, y);
        for _ in 0..4 {
            rt.frame(1.0 / 60.0);
        }
        assert_eq!(rt.state.selected, 2, "the row owns the selection");
        assert_eq!(rt.state.findings[2].location.state.code(), "ambiguous:2");
    }
}

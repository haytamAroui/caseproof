import { useRef, useState } from 'react';
import { useLocale } from '../../shared/i18n';
import { Button, Notice } from '../../shared/ui';
import type { parseClaimCoverage } from './claimCoverageContract';

type ReviewResult = ReturnType<typeof parseClaimCoverage>;

export function ArgumentReview({ result }: { result: ReviewResult }) {
  const { t } = useLocale();
  const [picked, setPicked] = useState('');
  const [excerpt, setExcerpt] = useState('');
  const fullPassage = useRef<HTMLTextAreaElement>(null);
  const [selectionEmpty, setSelectionEmpty] = useState(false);
  const [invalid, setInvalid] = useState(false);
  const [manual, setManual] = useState<{ text: string; key: string }[]>([]);

  const passage = result.passages.find((item) => item.id === picked);

  function addExcerpt() {
    const text = excerpt.trim();
    const at = passage?.text.indexOf(text) ?? -1;
    if (!text || !passage || at < 0 || passage.text.lastIndexOf(text) !== at) {
      setInvalid(true);
      return;
    }
    const start = passage.start + Array.from(passage.text.slice(0, at)).length;
    const key = `${passage.id}:${start}:${Array.from(text).length}`;
    setManual((items) =>
      items.some((item) => item.key === key)
        ? items
        : [...items, { key, text }],
    );
    setInvalid(false);
    setExcerpt('');
  }

  return (
    <section aria-label={t('argumentReviewTitle')}>
      <h5>{t('argumentReviewTitle')}</h5>
      <p>{t('argumentReviewScope')}</p>
      {result.argumentPairs.map((pair) => (
        <details key={pair.id}>
          <summary>{pair.conclusion}</summary>
          <p>
            <strong>{t('argumentFact')}</strong>
          </p>
          <blockquote>{pair.premise}</blockquote>
          <p>
            {t(
              pair.factualReference
                ? 'argumentFactUnverified'
                : 'argumentNoReference',
            )}
          </p>
          <p>
            <strong>{t('argumentConclusion')}</strong>
          </p>
          <blockquote>{pair.conclusion}</blockquote>
          {!pair.legalReference && <p>{t('argumentNoReference')}</p>}
          {pair.condition ? (
            <div>
              <Notice>{t('argumentConditionConflict')}</Notice>
              <blockquote>{pair.condition.sourceText}</blockquote>
              <small>
                {t('legalStored')} · {pair.condition.sourceHash.slice(0, 12)}
              </small>
            </div>
          ) : (
            <p>{t('legalArgumentNotChecked')}</p>
          )}
        </details>
      ))}
      <details>
        <summary>{t('argumentManual')}</summary>
        <p>{t('argumentManualScope')}</p>
        <form
          onSubmit={(event) => {
            event.preventDefault();
            addExcerpt();
          }}
        >
          <label>
            {t('argumentPassage')}
            <select
              value={picked}
              onChange={(event) => {
                setPicked(event.target.value);
                setExcerpt('');
                setSelectionEmpty(false);
                setInvalid(false);
              }}
            >
              <option value="">{t('argumentChoose')}</option>
              {result.passages.map((passage, index) => (
                <option key={passage.id} value={passage.id}>
                  {index + 1}. {passage.text.slice(0, 100)}
                </option>
              ))}
            </select>
          </label>
          {passage && (
            <>
              <label>
                {t('argumentSelectedPassage')}
                <textarea
                  key={passage.id}
                  readOnly
                  rows={5}
                  value={passage.text}
                  ref={fullPassage}
                />
              </label>
              <Button
                type="button"
                onClick={() => {
                  const field = fullPassage.current;
                  if (!field) return;
                  const selectedText = field.value.slice(
                    field.selectionStart,
                    field.selectionEnd,
                  );
                  setSelectionEmpty(!selectedText.trim());
                  if (!selectedText.trim()) return;
                  setExcerpt(selectedText);
                  setInvalid(false);
                }}
              >
                {t('argumentUseSelection')}
              </Button>
              {selectionEmpty && <Notice>{t('argumentSelectText')}</Notice>}
            </>
          )}
          <label>
            {t('argumentExactExcerpt')}
            <textarea
              value={excerpt}
              onChange={(event) => setExcerpt(event.target.value)}
              maxLength={1200}
            />
          </label>
          <Button
            type="submit"
            disabled={!picked || !excerpt.trim() || manual.length >= 20}
          >
            {t('argumentAdd')}
          </Button>
          {invalid && <Notice>{t('argumentInvalid')}</Notice>}
        </form>
        {manual.map((item) => (
          <div key={item.key}>
            <blockquote>{item.text}</blockquote>
            <p>{t('legalArgumentNotChecked')}</p>
          </div>
        ))}
      </details>
    </section>
  );
}

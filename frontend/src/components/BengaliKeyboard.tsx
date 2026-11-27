/**
 * On-screen Bengali keyboard.
 *
 * Windows ships with no Bangla layout by default, so typing Bengali was
 * impossible without changing system settings. This panel writes directly into
 * the composer, in the standard Bangla (Unicode) order.
 */

interface Props {
  onKey: (text: string) => void
  onClose: () => void
}

const ROWS: string[][] = [
  ['অ', 'আ', 'ই', 'ঈ', 'উ', 'ঊ', 'ঋ', 'এ', 'ঐ', 'ও', 'ঔ'],
  ['ক', 'খ', 'গ', 'ঘ', 'ঙ', 'চ', 'ছ', 'জ', 'ঝ', 'ঞ'],
  ['ট', 'ঠ', 'ড', 'ঢ', 'ণ', 'ত', 'থ', 'দ', 'ধ', 'ন'],
  ['প', 'ফ', 'ব', 'ভ', 'ম', 'য', 'র', 'ল', 'শ', 'ষ'],
  ['স', 'হ', 'ড়', 'ঢ়', 'য়', 'ৎ', 'ং', 'ঃ', 'ঁ', '্'],
  ['া', 'ি', 'ী', 'ু', 'ূ', 'ৃ', 'ে', 'ৈ', 'ো', 'ৌ'],
  ['০', '১', '২', '৩', '৪', '৫', '৬', '৭', '৮', '৯'],
]

export function BengaliKeyboard({ onKey, onClose }: Props) {
  return (
    <div className="bnk" role="dialog" aria-label="Bengali keyboard">
      <div className="bnk-head">
        <span>বাংলা কিবোর্ড</span>
        <button className="bnk-close" onClick={onClose} aria-label="close">
          ×
        </button>
      </div>
      {ROWS.map((row, i) => (
        <div className="bnk-row" key={i}>
          {row.map((ch) => (
            <button key={ch} className="bnk-key" onClick={() => onKey(ch)}>
              {ch}
            </button>
          ))}
        </div>
      ))}
      <div className="bnk-row">
        <button className="bnk-key wide" onClick={() => onKey(' ')}>
          space
        </button>
        <button className="bnk-key" onClick={() => onKey('।')}>
          ।
        </button>
        <button className="bnk-key" onClick={() => onKey(',')}>
          ,
        </button>
        <button className="bnk-key" onClick={() => onKey('?')}>
          ?
        </button>
        <button className="bnk-key wide" onClick={() => onKey('\b')}>
          ⌫
        </button>
      </div>
    </div>
  )
}

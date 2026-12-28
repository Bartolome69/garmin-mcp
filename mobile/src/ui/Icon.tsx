// SF Symbols on iOS, Material Symbols on Android, by one semantic name, at the
// standard sizes: 17 pt in rows, 22 pt toolbar on iOS; 24 for the tab bar on both
// (outline only, selection is shown by the label colour); 24 dp everywhere on Android. Every icon that means something
// carries an accessibility label.
import { SymbolView, type AndroidSymbol } from 'expo-symbols';
import { Platform } from 'react-native';
import type { SFSymbol } from 'sf-symbols-typescript';

import { tones, type ToneName } from '../theme/calm';

export const ICONS = {
  today: { ios: 'sun.max', android: 'today' },
  plan: { ios: 'list.bullet.rectangle.portrait', android: 'calendar_month' },
  progress: { ios: 'chart.line.uptrend.xyaxis', android: 'show_chart' },
  coach: { ios: 'bubble.left', android: 'forum' },
  you: { ios: 'person.crop.circle', android: 'person' },
  arrowUp: { ios: 'arrow.up', android: 'arrow_upward' },
  arrowDown: { ios: 'arrow.down', android: 'arrow_downward' },
  done: { ios: 'checkmark.circle.fill', android: 'check_circle' },
  onWatch: { ios: 'watch.analog', android: 'watch' },
  chevronRight: { ios: 'chevron.right', android: 'chevron_right' },
  chevronLeft: { ios: 'chevron.left', android: 'chevron_left' },
  add: { ios: 'plus', android: 'add' },
  remove: { ios: 'minus', android: 'remove' },
  more: { ios: 'ellipsis', android: 'more_horiz' },
  send: { ios: 'arrow.up', android: 'send' },
  stop: { ios: 'stop.fill', android: 'stop' },
  error: { ios: 'exclamationmark.circle', android: 'error' },
  sync: { ios: 'arrow.triangle.2.circlepath', android: 'sync' },
  race: { ios: 'flag', android: 'flag' },
  edit: { ios: 'pencil', android: 'edit' },
  close: { ios: 'xmark', android: 'close' },
  check: { ios: 'checkmark', android: 'check' },
  warning: { ios: 'exclamationmark.triangle', android: 'warning' },
  info: { ios: 'info.circle', android: 'info' },
  grip: { ios: 'line.3.horizontal', android: 'drag_indicator' },
  share: { ios: 'square.and.arrow.up', android: 'share' },
  thumbUp: { ios: 'hand.thumbsup', android: 'thumb_up' },
  thumbDown: { ios: 'hand.thumbsdown', android: 'thumb_down' },
  chevronDown: { ios: 'chevron.down', android: 'expand_more' },
  chevronUp: { ios: 'chevron.up', android: 'expand_less' },
  search: { ios: 'magnifyingglass', android: 'search' },
  link: { ios: 'link', android: 'link' },
  swap: { ios: 'arrow.left.arrow.right', android: 'swap_horiz' },
  list: { ios: 'list.bullet', android: 'format_list_bulleted' },
  timer: { ios: 'timer', android: 'timer' },
  note: { ios: 'note.text', android: 'sticky_note_2' },
  trash: { ios: 'trash', android: 'delete' },
  backspace: { ios: 'delete.left', android: 'backspace' },
  cloudOff: { ios: 'icloud.slash', android: 'cloud_off' },
  dumbbell: { ios: 'dumbbell', android: 'fitness_center' },
  bang: { ios: 'exclamationmark', android: 'priority_high' },
} as const satisfies Record<string, { ios: SFSymbol; iosSelected?: SFSymbol; android: AndroidSymbol }>;

export type IconName = keyof typeof ICONS;
export type IconContext = 'row' | 'toolbar' | 'tab';

export function iconSize(context: IconContext, os: string = Platform.OS): number {
  if (os === 'android' || context === 'tab') return 24;
  return context === 'toolbar' ? 22 : 17;
}

type Tone = ToneName;

export function Icon({ name, context = 'row', size, tone = 'text', label, selected = false }: {
  name: IconName;
  context?: IconContext;
  /** A size the design names (the Race tag's 16 pt flag, a status mark's 11 pt glyph); else the context's size. */
  size?: number;
  tone?: Tone;
  /** Spoken by VoiceOver and TalkBack. Leave out only for decoration beside words that say the same. */
  label?: string;
  selected?: boolean;
}) {
  const icon: { ios: SFSymbol; iosSelected?: SFSymbol; android: AndroidSymbol } = ICONS[name];
  return (
    <SymbolView
      name={{ ios: selected && icon.iosSelected ? icon.iosSelected : icon.ios, android: icon.android }}
      size={size ?? iconSize(context)}
      tintColor={tones[tone]}
      accessible={!!label}
      accessibilityLabel={label}
      importantForAccessibility={label ? 'yes' : 'no-hide-descendants'}
    />
  );
}

export const TIMELINE_MIN = 1893;
export const TIMELINE_MAX = 2026;

export interface TimelineEvent {
  year: number;
  label: string;
}

/** 武汉大学关键历史节点 */
export const KEY_EVENTS: TimelineEvent[] = [
  { year: 1893, label: "自强学堂创建" },
  { year: 1928, label: "定名武汉大学" },
  { year: 1931, label: "老斋舍建成" },
  { year: 1935, label: "图书馆建成" },
  { year: 2000, label: "四校合并" },
  { year: 2026, label: "现在" },
];

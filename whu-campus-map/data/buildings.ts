export interface Building {
  id: string;
  name: string;
  year: number;
  style: string;
  description: string;
  /** WGS84 经度 */
  lon: number;
  /** WGS84 纬度 */
  lat: number;
  tags: string[];
}

/**
 * 武汉大学（文理学部）真实地标。
 * 经纬度来自 OpenStreetMap 实际 POI / 建筑足迹质心（WGS84），
 * 让插画地图在相对位置上尽量贴近真实校园。
 */
/** 与该建筑对应的“事件化”文案（时光轴/年表用） */
export function buildingMilestone(b: Building): string {
  switch (b.id) {
    case "paiFang":
      return `牌坊复立于现址`;
    case "luoJiaShan":
      return `落驾山更名珞珈山`;
    case "lingBoMen":
      return `凌波栈桥与天然泳池启用`;
    case "wanLinMuseum":
      return `万林艺术博物馆开馆`;
    case "kunPengGuangChang":
      return `鲲鹏雕塑落成`;
    case "xingZhengLou":
      return `工学院大楼落成`;
    case "laozhaiShe":
      return `老斋舍建成`;
    case "oldLibrary":
      return `老图书馆落成`;
    default:
      return `${b.name}建成`;
  }
}

export const buildings: Building[] = [
  {
    id: "paiFang",
    name: "国立武汉大学牌坊",
    year: 2013,
    style: "石质牌坊",
    description:
      "校门石牌坊，正面镌刻『国立武汉大学』。1931 年始建于街道口，2013 年复建于现址，是武大最具辨识度的入口地标。",
    lon: 114.352697,
    lat: 30.535693,
    tags: ["地标", "校门"],
  },
  {
    id: "xingZhengLou",
    name: "行政楼",
    year: 1936,
    style: "中西合璧",
    description:
      "原国立武汉大学工学院大楼，20 世纪 30 年代早期建筑群之一。绿瓦歇山顶与西式柱廊相映，如今是学校行政中心。",
    lon: 114.360942,
    lat: 30.539704,
    tags: ["民国", "地标"],
  },
  {
    id: "wanLinMuseum",
    name: "万林艺术博物馆",
    year: 2015,
    style: "现代艺术馆",
    description:
      "珞珈山脚的现代艺术馆，2015 年由校友陈东升捐建。建筑如一尊卧于山前的奇石，馆藏丰厚，展出不断。",
    lon: 114.357601,
    lat: 30.53893,
    tags: ["艺术", "地标"],
  },
  {
    id: "kunPengGuangChang",
    name: "鲲鹏广场",
    year: 1982,
    style: "广场景观",
    description:
      "鲲鹏展翅雕塑广场，1982 年落成，是樱花季经典打卡点，也是许多武大学子毕业照的取景地。",
    lon: 114.35638,
    lat: 30.54094,
    tags: ["雕塑", "地标"],
  },
  {
    id: "laozhaiShe",
    name: "老斋舍",
    year: 1931,
    style: "民国建筑",
    description:
      "依山而建的『樱花城堡』：琉璃瓦、红漆门与百步梯，1931 年落成，曾是学生宿舍。每年春天樱花如雪覆檐，沿百步梯直抵樱顶。",
    lon: 114.35832,
    lat: 30.54186,
    tags: ["樱花", "民国"],
  },
  {
    id: "oldLibrary",
    name: "老图书馆",
    year: 1935,
    style: "故宫式建筑",
    description:
      "坐落于樱顶之上的早期建筑代表作，重檐歇山与孔雀蓝琉璃瓦，1935 年落成。古籍珍藏于此，登楼可远眺东湖。",
    lon: 114.35815,
    lat: 30.542528,
    tags: ["民国", "古籍", "地标"],
  },
  {
    id: "lingBoMen",
    name: "凌波门",
    year: 1990,
    style: "东湖栈桥",
    description:
      "东湖之滨的凌波栈桥与天然泳池，20 世纪 90 年代武大人的夏日记忆。日出时分的桥头与湖畔绿道，最是浪漫。",
    lon: 114.36515,
    lat: 30.54565,
    tags: ["东湖", "观景"],
  },
  {
    id: "luoJiaShan",
    name: "珞珈山",
    year: 1928,
    style: "自然山体",
    description:
      "校园南端主峰，海拔 118.5 米。『珞珈』意为美玉，早期建筑群依山而筑，环山步道四季皆有风景。",
    lon: 114.36462,
    lat: 30.536943,
    tags: ["山景", "俯瞰"],
  },
];

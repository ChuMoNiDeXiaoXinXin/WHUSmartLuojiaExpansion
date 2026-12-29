import type { Metadata, Viewport } from "next";
import { ThemeProvider } from "@/lib/ThemeContext";
import "leaflet/dist/leaflet.css";
import "./globals.css";

const SITE_URL = process.env.NEXT_PUBLIC_SITE_URL ?? "http://localhost:3000";

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: {
    default: "珞珈时光 · 武汉大学",
    template: "%s · 珞珈时光",
  },
  description:
    "沉浸式校园探索地图 —— 以插画风格呈现武汉大学珞珈山建筑群、四季风光与百年历史。",
  keywords: [
    "武汉大学",
    "珞珈山",
    "武大地图",
    "樱花",
    "老斋舍",
    "图书馆",
    "校园导览",
  ],
  authors: [{ name: "珞珈时光" }],
  creator: "珞珈时光",
  openGraph: {
    type: "website",
    siteName: "珞珈时光 · 武汉大学",
    title: "珞珈时光 · 武汉大学",
    description: "沉浸式校园探索地图 —— 插画风格呈现武大百年风物与四季光影。",
    locale: "zh_CN",
    url: SITE_URL,
  },
  twitter: {
    card: "summary",
    title: "珞珈时光 · 武汉大学",
    description: "沉浸式校园探索地图",
  },
  robots: {
    index: true,
    follow: true,
  },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: "#FBEAF0",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="zh-CN">
      <body>
        <ThemeProvider>{children}</ThemeProvider>
      </body>
    </html>
  );
}

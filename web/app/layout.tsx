import type { Metadata } from 'next';
import '@livekit/components-styles';
import './globals.css';
import { plexMono, plexSans } from './consult/fonts';

export const metadata: Metadata = {
  title: '询价工作台 · Persona',
  description: 'AI 询价电话工作台：贴任务、出清单、打电话、出回传',
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="zh-CN">
      <body className={`${plexSans.variable} ${plexMono.variable}`}>{children}</body>
    </html>
  );
}

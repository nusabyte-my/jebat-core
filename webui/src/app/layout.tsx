import type { Metadata } from 'next';
import { Inter, JetBrains_Mono, Space_Grotesk } from 'next/font/google';
import './globals.css';

// Three type roles, three families (BRAND_ASSETS.md): display / body / utility.
const grotesk = Space_Grotesk({
  subsets: ['latin'],
  variable: '--font-display',
  display: 'swap',
});

const inter = Inter({
  subsets: ['latin'],
  variable: '--font-body',
  display: 'swap',
});

const jetbrains = JetBrains_Mono({
  subsets: ['latin'],
  variable: '--font-mono',
  display: 'swap',
});

export const metadata: Metadata = {
  title: 'JEBAT - the self-hosted AI agent workstation',
  description: 'Run AI agents on your own machines: your code, your keys, your rules. CLI, MCP server and WebUI in one sovereign workstation.',
};


export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className={`${grotesk.variable} ${inter.variable} ${jetbrains.variable} font-ui antialiased`}>
        {children}
      </body>
    </html>
  );
}
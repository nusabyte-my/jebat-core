'use client';

export const dynamic = 'force-dynamic';

import * as React from 'react';
import { useRouter } from 'next/navigation';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { AuthProvider, useAuth } from '@/lib/auth-provider';
import { setRemember as setRememberStorage } from '@/store/auth';
import { KeyRound } from 'lucide-react';

function LoginForm() {
  const router = useRouter();
  const { isAuthenticated, login } = useAuth();
  const [apiKey, setApiKey] = React.useState('');
  const [label, setLabel] = React.useState('');
  const [error, setError] = React.useState('');
  const [remember, setRemember] = React.useState(false);

  React.useEffect(() => {
    if (isAuthenticated) router.replace('/dashboard/chat');
  }, [isAuthenticated, router]);

  function connect(e: React.FormEvent) {
    e.preventDefault();
    const key = apiKey.trim();
    if (!key) {
      setError('Paste an API key first.');
      return;
    }
    if (!/^[A-Za-z0-9._-]{16,}$/.test(key)) {
      setError('That does not look like a JEBAT API key (min 16 chars, no spaces).');
      return;
    }
    setRememberStorage(remember);
    setError('');
    login(key, '', {
      id: 'operator',
      username: label.trim() || 'operator',
      email: '',
      role: 'operator',
    });
    router.replace('/dashboard/chat');
  }

  return (
    <div className="min-h-screen grid place-items-center p-6">
      <Card className="w-full max-w-md">
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <KeyRound className="h-5 w-5" /> Connect to JEBAT
          </CardTitle>
          <CardDescription>
            Paste an API key. It is stored only in this browser and sent as{' '}
            <code>Authorization: Bearer</code> — never baked into the app.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={connect} className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="api-key">API key</Label>
              <Input
                id="api-key"
                type="password"
                autoComplete="off"
                placeholder="jebat-..."
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="key-label">Label (optional)</Label>
              <Input
                id="key-label"
                placeholder="operator"
                value={label}
                onChange={(e) => setLabel(e.target.value)}
              />
            </div>
            <label className="flex items-center gap-2 text-sm text-muted-foreground">
              <input
                type="checkbox"
                checked={remember}
                onChange={(e) => setRemember(e.target.checked)}
              />
              Remember this key on this device
            </label>
            {error && <p className="text-sm text-red-600">{error}</p>}
            <Button type="submit" className="w-full">
              Connect
            </Button>
            <p className="text-xs text-muted-foreground">
              No key yet? Ask the server admin — rotation lives at{' '}
              <code>POST /api/auth/rotate-key</code>.
            </p>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}

export default function LoginPage() {
  return (
    <AuthProvider>
      <LoginForm />
    </AuthProvider>
  );
}

import type { NextAuthOptions } from "next-auth";
import type { JWT } from "next-auth/jwt";
import GoogleProvider from "next-auth/providers/google";

const CALENDAR_SCOPES = [
  "openid",
  "email",
  "profile",
  "https://www.googleapis.com/auth/calendar.events",
  "https://www.googleapis.com/auth/calendar.readonly",
].join(" ");

async function syncTokenWithBackend(params: {
  email?: string | null;
  name?: string | null;
  picture?: string | null;
  accessToken?: string;
  refreshToken?: string;
  expiresAt?: number;
}): Promise<void> {
  const backendUrl = (process.env.NEXT_PUBLIC_BACKEND_URL || "").replace(/\/+$/, "");
  const internalSecret = process.env.BACKEND_INTERNAL_SECRET || "";
  if (!backendUrl || !internalSecret || !params.email) return;

  try {
    await fetch(`${backendUrl}/auth/sync-token`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Secret": internalSecret,
      },
      body: JSON.stringify({
        email: params.email,
        name: params.name || params.email.split("@")[0],
        picture: params.picture || null,
        access_token: params.accessToken || null,
        refresh_token: params.refreshToken || null,
        expires_at: params.expiresAt || null,
      }),
    });
  } catch (err) {
    console.error("Failed to sync OAuth token to backend:", err);
  }
}

async function refreshGoogleAccessToken(token: JWT): Promise<JWT> {
  try {
    if (!token.refreshToken) {
      return { ...token, error: "RefreshAccessTokenError" };
    }

    const params = new URLSearchParams({
      client_id: process.env.GOOGLE_CLIENT_ID || "",
      client_secret: process.env.GOOGLE_CLIENT_SECRET || "",
      grant_type: "refresh_token",
      refresh_token: token.refreshToken,
    });

    const response = await fetch("https://oauth2.googleapis.com/token", {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: params.toString(),
    });

    const refreshed = await response.json();
    if (!response.ok) {
      throw new Error(refreshed?.error_description || "Token refresh failed");
    }

    const expiresAt = Math.floor(Date.now() / 1000) + Number(refreshed.expires_in || 3600);
    const updatedToken: JWT = {
      ...token,
      accessToken: refreshed.access_token,
      expiresAt,
      refreshToken: refreshed.refresh_token || token.refreshToken,
      error: undefined,
    };

    await syncTokenWithBackend({
      email: token.email,
      name: token.name,
      picture: token.picture,
      accessToken: updatedToken.accessToken,
      refreshToken: updatedToken.refreshToken,
      expiresAt: updatedToken.expiresAt,
    });

    return updatedToken;
  } catch (error) {
    console.error("Error refreshing Google access token:", error);
    return { ...token, error: "RefreshAccessTokenError" };
  }
}

export const authOptions: NextAuthOptions = {
  providers: [
    GoogleProvider({
      clientId: process.env.GOOGLE_CLIENT_ID || "",
      clientSecret: process.env.GOOGLE_CLIENT_SECRET || "",
      authorization: {
        params: {
          scope: CALENDAR_SCOPES,
          prompt: "consent",
          access_type: "offline",
          response_type: "code",
        },
      },
    }),
  ],
  secret: process.env.NEXTAUTH_SECRET,
  session: {
    strategy: "jwt",
  },
  callbacks: {
    async jwt({ token, account, user }) {
      // Initial sign-in
      if (account && user) {
        const expiresAt = account.expires_at || Math.floor(Date.now() / 1000) + 3500;
        const nextToken: JWT = {
          ...token,
          accessToken: account.access_token,
          refreshToken: account.refresh_token || token.refreshToken,
          expiresAt,
          error: undefined,
        };

        await syncTokenWithBackend({
          email: user.email,
          name: user.name,
          picture: user.image,
          accessToken: nextToken.accessToken,
          refreshToken: nextToken.refreshToken,
          expiresAt: nextToken.expiresAt,
        });

        return nextToken;
      }

      // Return previous token if not close to expiry (60s buffer)
      if (token.expiresAt && Date.now() < (token.expiresAt - 60) * 1000) {
        return token;
      }

      return refreshGoogleAccessToken(token);
    },
    async session({ session, token }) {
      session.accessToken = token.accessToken;
      session.error = token.error;
      return session;
    },
  },
};

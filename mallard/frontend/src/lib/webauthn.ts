import { ApiError } from './api';

export function b64urlToBuffer(value: string): ArrayBuffer {
  const base64 = value.replaceAll('-', '+').replaceAll('_', '/');
  const padded = base64 + '='.repeat((4 - (base64.length % 4)) % 4);
  const binary = atob(padded);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.codePointAt(i) ?? 0;
  return bytes.buffer as ArrayBuffer;
}

export function bufferToB64url(buffer: ArrayBuffer | ArrayBufferView): string {
  const bytes = buffer instanceof ArrayBuffer
    ? new Uint8Array(buffer)
    : new Uint8Array(buffer.buffer, buffer.byteOffset, buffer.byteLength);
  let binary = '';
  for (let i = 0; i < bytes.byteLength; i++) binary += String.fromCodePoint(bytes[i]);
  return btoa(binary).replaceAll('+', '-').replaceAll('/', '_').replaceAll('=', '');
}

export function passkeysSupported(): boolean {
  return typeof window !== 'undefined' && Boolean(window.PublicKeyCredential) && Boolean(navigator.credentials);
}

export function prepareRequestOptions(options: Record<string, unknown>): PublicKeyCredentialRequestOptions {
  const prepared: Record<string, any> = { ...options };
  if (prepared.challenge) prepared.challenge = b64urlToBuffer(String(prepared.challenge));
  if (Array.isArray(prepared.allowCredentials)) {
    prepared.allowCredentials = prepared.allowCredentials.map((cred: Record<string, unknown>) => ({
      ...cred,
      id: b64urlToBuffer(String(cred.id))
    }));
  }
  if (Array.isArray(prepared.excludeCredentials)) {
    prepared.excludeCredentials = prepared.excludeCredentials.map((cred: Record<string, unknown>) => ({
      ...cred,
      id: b64urlToBuffer(String(cred.id))
    }));
  }
  return prepared as PublicKeyCredentialRequestOptions;
}

export function prepareCreationOptions(options: Record<string, unknown>): PublicKeyCredentialCreationOptions {
  const prepared: Record<string, any> = { ...options };
  if (prepared.challenge) prepared.challenge = b64urlToBuffer(String(prepared.challenge));
  if (prepared.user?.id) prepared.user = { ...prepared.user, id: b64urlToBuffer(String(prepared.user.id)) };
  if (Array.isArray(prepared.excludeCredentials)) {
    prepared.excludeCredentials = prepared.excludeCredentials.map((cred: Record<string, unknown>) => ({
      ...cred,
      id: b64urlToBuffer(String(cred.id))
    }));
  }
  return prepared as PublicKeyCredentialCreationOptions;
}

export function serializeAssertionCredential(credential: PublicKeyCredential): Record<string, unknown> {
  const response = credential.response as AuthenticatorAssertionResponse;
  const payload: Record<string, unknown> = {
    clientDataJSON: bufferToB64url(response.clientDataJSON),
    authenticatorData: bufferToB64url(response.authenticatorData),
    signature: bufferToB64url(response.signature)
  };
  if (response.userHandle) payload.userHandle = bufferToB64url(response.userHandle);
  return {
    id: credential.id,
    rawId: bufferToB64url(credential.rawId),
    type: credential.type,
    response: payload
  };
}

export function serializeAttestationCredential(credential: PublicKeyCredential): Record<string, unknown> {
  const response = credential.response as AuthenticatorAttestationResponse;
  const payload: Record<string, unknown> = {
    clientDataJSON: bufferToB64url(response.clientDataJSON),
    attestationObject: bufferToB64url(response.attestationObject)
  };
  if (typeof response.getTransports === 'function') {
    payload.transports = response.getTransports();
  }
  return {
    id: credential.id,
    rawId: bufferToB64url(credential.rawId),
    type: credential.type,
    response: payload
  };
}

export function describePasskeyError(err: unknown, action: 'sign-in' | 'registration' = 'sign-in'): string {
  if (err instanceof ApiError) return err.message;
  const name =
    err instanceof DOMException
      ? err.name
      : err && typeof err === 'object' && 'name' in err
        ? String((err as { name?: unknown }).name)
        : '';
  if (name === 'NotAllowedError') {
    return action === 'registration'
      ? 'Passkey registration was canceled or timed out.'
      : 'Passkey sign-in was canceled or timed out.';
  }
  if (name === 'SecurityError') return 'Passkeys require a secure HTTPS page context.';
  if (name === 'InvalidStateError') return 'A passkey for this device is already registered.';
  if (name === 'NotSupportedError') return 'Passkeys are not supported by this browser or device.';
  if (name === 'AbortError') return 'The passkey request was canceled.';
  if (err instanceof Error) return err.message;
  return action === 'registration' ? 'Passkey registration failed. Try again.' : 'Passkey sign-in failed. Try again.';
}

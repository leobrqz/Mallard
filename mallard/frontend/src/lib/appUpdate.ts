import { api } from '../lib/api';
import type { UpdateStatus } from '../lib/types';

export async function getAppUpdateStatus(): Promise<UpdateStatus> {
  return api<UpdateStatus>('/app-update/status');
}

export async function checkAppUpdate(): Promise<UpdateStatus> {
  return api<UpdateStatus>('/app-update/check', { method: 'POST' });
}

export async function installAppUpdate(): Promise<UpdateStatus> {
  return api<UpdateStatus>('/app-update/install', { method: 'POST' });
}

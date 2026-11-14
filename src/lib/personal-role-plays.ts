import type {
  RolePlayReport,
  RolePlayScenario,
  RolePlayTurn,
} from './ai/role-play-client';

const DATABASE_NAME = 'commio-personal-role-plays';
const DATABASE_VERSION = 1;
const SCENARIO_STORE = 'scenarios';
const SESSION_STORE = 'sessions';

export interface SavedRolePlayScenario {
  id: string;
  ownerId: string;
  name: string;
  scenario: RolePlayScenario;
  updatedAt: string;
}

export interface SavedRolePlaySession {
  id: string;
  ownerId: string;
  scenarioId: string;
  scenarioName: string;
  scenario: RolePlayScenario;
  interactionFormat: 'audio' | 'video';
  transcript: RolePlayTurn[];
  report: RolePlayReport;
  createdAt: string;
}

interface StoredScenario extends SavedRolePlayScenario {
  key: string;
}

interface StoredSession extends SavedRolePlaySession {
  key: string;
}

function accountId(): string {
  try {
    const user = JSON.parse(window.sessionStorage.getItem('commioUser') || '{}') as {
      id?: unknown;
      email?: unknown;
    };
    if (typeof user.id === 'string' && user.id.trim()) return user.id.trim().toLowerCase();
    if (typeof user.email === 'string' && user.email.trim()) return user.email.trim().toLowerCase();
  } catch (error) {
    console.warn('[Saved role-plays] Could not identify the signed-in account.', error);
  }
  return 'local-account';
}

function recordKey(ownerId: string, id: string): string {
  return `${ownerId}:${id}`;
}

function openDatabase(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    if (!('indexedDB' in window)) {
      reject(new Error('This browser does not support saved role-play storage.'));
      return;
    }
    const request = window.indexedDB.open(DATABASE_NAME, DATABASE_VERSION);
    request.onupgradeneeded = () => {
      const database = request.result;
      if (!database.objectStoreNames.contains(SCENARIO_STORE)) {
        database.createObjectStore(SCENARIO_STORE, { keyPath: 'key' });
      }
      if (!database.objectStoreNames.contains(SESSION_STORE)) {
        database.createObjectStore(SESSION_STORE, { keyPath: 'key' });
      }
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error || new Error('Could not open saved role-play storage.'));
    request.onblocked = () => reject(new Error('Saved role-play storage is blocked by another browser tab.'));
  });
}

function waitForTransaction(transaction: IDBTransaction): Promise<void> {
  return new Promise((resolve, reject) => {
    transaction.oncomplete = () => resolve();
    transaction.onerror = () =>
      reject(transaction.error || new Error('Could not update saved role-plays.'));
    transaction.onabort = () =>
      reject(transaction.error || new Error('The saved role-play update was cancelled.'));
  });
}

function requestResult<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error || new Error('Could not load saved role-plays.'));
  });
}

export async function listRolePlayScenarios(): Promise<SavedRolePlayScenario[]> {
  const ownerId = accountId();
  const database = await openDatabase();
  try {
    const transaction = database.transaction(SCENARIO_STORE, 'readonly');
    const stored = await requestResult(
      transaction.objectStore(SCENARIO_STORE).getAll() as IDBRequest<StoredScenario[]>,
    );
    return stored
      .filter((item) => item.ownerId === ownerId)
      .sort((left, right) => right.updatedAt.localeCompare(left.updatedAt));
  } finally {
    database.close();
  }
}

export async function saveRolePlayScenario(input: {
  id: string;
  name: string;
  scenario: RolePlayScenario;
}): Promise<SavedRolePlayScenario> {
  const ownerId = accountId();
  const saved: StoredScenario = {
    key: recordKey(ownerId, input.id),
    id: input.id,
    ownerId,
    name: input.name.trim() || input.scenario.simulatedPersonRole,
    scenario: input.scenario,
    updatedAt: new Date().toISOString(),
  };
  const database = await openDatabase();
  try {
    const transaction = database.transaction(SCENARIO_STORE, 'readwrite');
    transaction.objectStore(SCENARIO_STORE).put(saved);
    await waitForTransaction(transaction);
  } finally {
    database.close();
  }
  return saved;
}

export async function deleteRolePlayScenario(id: string): Promise<void> {
  const database = await openDatabase();
  try {
    const transaction = database.transaction(SCENARIO_STORE, 'readwrite');
    transaction.objectStore(SCENARIO_STORE).delete(recordKey(accountId(), id));
    await waitForTransaction(transaction);
  } finally {
    database.close();
  }
}

export async function listRolePlaySessions(scenarioId?: string): Promise<SavedRolePlaySession[]> {
  const ownerId = accountId();
  const database = await openDatabase();
  try {
    const transaction = database.transaction(SESSION_STORE, 'readonly');
    const stored = await requestResult(
      transaction.objectStore(SESSION_STORE).getAll() as IDBRequest<StoredSession[]>,
    );
    return stored
      .filter((item) => item.ownerId === ownerId && (!scenarioId || item.scenarioId === scenarioId))
      .sort((left, right) => right.createdAt.localeCompare(left.createdAt));
  } finally {
    database.close();
  }
}

export async function saveRolePlaySession(
  input: Omit<SavedRolePlaySession, 'ownerId'>,
): Promise<SavedRolePlaySession> {
  const ownerId = accountId();
  const saved: StoredSession = {
    ...input,
    ownerId,
    key: recordKey(ownerId, input.id),
  };
  const database = await openDatabase();
  try {
    const transaction = database.transaction(SESSION_STORE, 'readwrite');
    transaction.objectStore(SESSION_STORE).put(saved);
    await waitForTransaction(transaction);
  } finally {
    database.close();
  }
  return saved;
}

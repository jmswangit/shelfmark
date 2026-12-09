import type { Book, DisplayField } from '../types';

const toOptionalText = (value: unknown): string | undefined => {
  if (typeof value === 'string' && value.trim()) {
    return value.trim();
  }
  if (typeof value === 'number' && Number.isFinite(value)) {
    return String(value);
  }
  return undefined;
};

const toOptionalNumber = (value: unknown): number | undefined => {
  if (typeof value === 'number' && Number.isFinite(value)) {
    return value;
  }
  if (typeof value === 'string') {
    const parsed = Number(value);
    if (Number.isFinite(parsed)) {
      return parsed;
    }
  }
  return undefined;
};

const asRecord = (value: Record<string, unknown> | null | undefined): Record<string, unknown> => {
  if (value && typeof value === 'object') {
    return value;
  }
  return {};
};

const isDisplayField = (value: unknown): value is DisplayField =>
  typeof value === 'object' &&
  value !== null &&
  'label' in value &&
  'value' in value &&
  typeof value.label === 'string' &&
  typeof value.value === 'string';

export const bookFromRequestData = (bookData: Record<string, unknown> | null | undefined): Book => {
  const row = asRecord(bookData);
  const provider = toOptionalText(row.provider);
  const providerId = toOptionalText(row.provider_id);
  const title = toOptionalText(row.title) || 'Unknown title';

  return {
    id: provider && providerId ? `${provider}:${providerId}` : providerId || title || 'request',
    title,
    author: toOptionalText(row.author) || 'Unknown author',
    source: toOptionalText(row.source),
    provider,
    provider_id: providerId,
    preview: toOptionalText(row.preview),
    year: toOptionalText(row.year),
    series_name: toOptionalText(row.series_name),
    series_position: toOptionalNumber(row.series_position),
    series_count: toOptionalNumber(row.series_count),
    subtitle: toOptionalText(row.subtitle),
    source_url: toOptionalText(row.source_url),
    // Passed through when the request snapshot carries them so the fulfil
    // page can render the same book summary as the searched-book page.
    description: toOptionalText(row.description),
    cover_aspect:
      row.cover_aspect === 'square' || row.cover_aspect === 'portrait'
        ? row.cover_aspect
        : undefined,
    display_fields: Array.isArray(row.display_fields)
      ? row.display_fields.filter(isDisplayField)
      : undefined,
  };
};

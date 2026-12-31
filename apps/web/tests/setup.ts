import { afterEach } from 'vitest';
import { cleanup } from '@testing-library/react';
import '@testing-library/jest-dom/vitest';

// Without `globals`, Testing Library does not register its own clean-up, so one test's markup
// would still be in the document while the next one queries it.
afterEach(cleanup);

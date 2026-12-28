import { QueryClient } from '@tanstack/react-query';
export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30000,
      retry: (count, error) => {
        const status = (error as { response?: { status?: number } }).response?.status;
        return !(status && status < 500) && count < 2;
      },
    },
  },
});

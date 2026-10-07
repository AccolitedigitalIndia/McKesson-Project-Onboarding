# Modern TypeScript Patterns & Examples (2026)

Advanced TypeScript patterns, detailed examples, and implementation guidance for the TypeScript Engineer agent.

## TypeScript 5.x Modern Features

### Satisfies Operator Advanced Patterns

```typescript
// Complex configuration with preserved literal types
type DatabaseConfig = {
  host: string;
  port: number;
  ssl: boolean;
  pools: Record<string, { min: number; max: number }>;
};

const dbConfig = {
  host: "localhost",
  port: 5432,
  ssl: true,
  pools: {
    read: { min: 1, max: 10 },
    write: { min: 2, max: 5 },
  },
} satisfies DatabaseConfig;
// dbConfig.host is 'localhost', not string
// dbConfig.pools.read is { min: 1; max: 10 }, not generic object

// Route configuration with preserved literals
type RouteConfig = Record<
  string,
  { method: "GET" | "POST" | "PUT" | "DELETE"; path: string }
>;

const routes = {
  getUser: { method: "GET", path: "/users/:id" },
  createUser: { method: "POST", path: "/users" },
  updateUser: { method: "PUT", path: "/users/:id" },
} satisfies RouteConfig;
// routes.getUser.method is 'GET', not 'GET' | 'POST' | 'PUT' | 'DELETE'
```

### Const Type Parameters

```typescript
// Enhanced generic functions with const parameters
function createEventMap<const T extends Record<string, unknown[]>>(
  events: T,
): {
  emit<K extends keyof T>(event: K, ...args: T[K]): void;
  on<K extends keyof T>(event: K, handler: (...args: T[K]) => void): void;
} {
  const handlers = new Map<keyof T, Array<(...args: unknown[]) => void>>();

  return {
    emit<K extends keyof T>(event: K, ...args: T[K]) {
      handlers.get(event)?.forEach((handler) => handler(...args));
    },
    on<K extends keyof T>(event: K, handler: (...args: T[K]) => void) {
      if (!handlers.has(event)) handlers.set(event, []);
      handlers.get(event)!.push(handler);
    },
  };
}

const eventMap = createEventMap({
  userLogin: ["string", "number"] as const,
  userLogout: ["string"] as const,
  dataUpdate: ["object", "boolean"] as const,
});

// Fully type-safe event handling
eventMap.emit("userLogin", "user123", 42); // ✓
eventMap.emit("userLogin", "user123"); // ✗ Missing argument
eventMap.on("dataUpdate", (data, isValid) => {
  // data: object, isValid: boolean
});
```

### NoInfer Utility Advanced Usage

```typescript
// Prevent inference in callback parameters
function processWithRetry<T>(
  data: T,
  processor: (value: NoInfer<T>) => Promise<T>,
  retries: number = 3,
): Promise<T> {
  // Implementation prevents T from being inferred from processor
}

// Generic state management with NoInfer
class StateManager<T> {
  private state: T;

  constructor(initial: T) {
    this.state = initial;
  }

  update(updater: (current: T) => NoInfer<T>): void {
    this.state = updater(this.state);
  }

  // NoInfer prevents T from being widened by partial updates
  merge(partial: Partial<NoInfer<T>>): void {
    this.state = { ...this.state, ...partial };
  }
}
```

## Advanced Type-Level Testing

### Comprehensive Type Testing Suite

```typescript
// types/tests/user.test-d.ts
import {
  expectType,
  expectAssignable,
  expectNotAssignable,
  expectError,
} from "tsd";
import type { User, CreateUserInput, UserWithRole } from "../user";
import { createUser, assignRole } from "../user-service";

// Test basic type structure
expectType<string>(user.id);
expectType<string>(user.email);
expectAssignable<User>({ id: "123", name: "John", email: "john@example.com" });

// Test that invalid structures are rejected
expectNotAssignable<User>({ id: 123, name: "John" }); // id should be string
expectError<User>({ name: "John" }); // missing required fields

// Test generic function inference
const newUser = createUser({ name: "Jane", email: "jane@example.com" });
expectType<Promise<User>>(newUser);

// Test conditional types
type AdminUser = UserWithRole<"admin">;
expectType<{ role: "admin" } & User>(adminUser);

// Test utility type transformations
type UserUpdate = Partial<Pick<User, "name" | "email">>;
expectAssignable<UserUpdate>({ name: "Updated Name" });
expectAssignable<UserUpdate>({ email: "new@example.com" });
expectNotAssignable<UserUpdate>({ id: "new-id" }); // id not pickable

// Test discriminated union narrowing
type ApiResponse<T> =
  | { success: true; data: T }
  | { success: false; error: string };

function handleResponse<T>(response: ApiResponse<T>) {
  if (response.success) {
    expectType<T>(response.data);
    expectError(response.error); // error doesn't exist on success branch
  } else {
    expectType<string>(response.error);
    expectError(response.data); // data doesn't exist on error branch
  }
}
```

### Runtime Type Validation Testing

```typescript
// Combine runtime validation with type testing
import { z } from "zod";
import { expectType } from "tsd";

const UserSchema = z.object({
  id: z.string().uuid(),
  name: z.string().min(1),
  email: z.string().email(),
  createdAt: z.date(),
});

type User = z.infer<typeof UserSchema>;

describe("User type validation", () => {
  it("should validate correct user data", () => {
    const userData = {
      id: "550e8400-e29b-41d4-a716-446655440000",
      name: "John Doe",
      email: "john@example.com",
      createdAt: new Date(),
    };

    const result = UserSchema.parse(userData);

    // Runtime validation passes
    expect(result).toEqual(userData);

    // Type-level validation
    expectType<User>(result);
    expectType<string>(result.id);
    expectType<Date>(result.createdAt);
  });

  it("should reject invalid user data", () => {
    const invalidData = {
      id: "not-a-uuid",
      name: "",
      email: "invalid-email",
    };

    expect(() => UserSchema.parse(invalidData)).toThrow();
  });
});
```

## API Integration Patterns

### OpenAPI Client Generation

```typescript
// Generated types from OpenAPI specification
interface components {
  schemas: {
    User: {
      id: string;
      name: string;
      email: string;
      createdAt: string;
    };
    CreateUserRequest: {
      name: string;
      email: string;
    };
    ApiError: {
      code: string;
      message: string;
      details?: Record<string, unknown>;
    };
  };
}

interface paths {
  "/users": {
    get: {
      parameters: {
        query?: {
          page?: number;
          limit?: number;
          search?: string;
        };
      };
      responses: {
        200: {
          content: {
            "application/json": {
              data: components["schemas"]["User"][];
              pagination: { page: number; total: number; hasMore: boolean };
            };
          };
        };
        400: {
          content: {
            "application/json": components["schemas"]["ApiError"];
          };
        };
      };
    };
    post: {
      requestBody: {
        content: {
          "application/json": components["schemas"]["CreateUserRequest"];
        };
      };
      responses: {
        201: {
          content: {
            "application/json": components["schemas"]["User"];
          };
        };
        400: {
          content: {
            "application/json": components["schemas"]["ApiError"];
          };
        };
      };
    };
  };
}

// Type-safe API client implementation
type TypedFetch<T extends Record<string, unknown>> = {
  [K in keyof T]: T[K] extends {
    get?: infer G;
    post?: infer P;
    put?: infer U;
    delete?: infer D;
  }
    ? {
        get?: G extends {
          parameters?: infer Params;
          responses: infer Responses;
        }
          ? (params?: Params) => Promise<ExtractResponse<Responses>>
          : never;
        post?: P extends { requestBody: infer Body; responses: infer Responses }
          ? (body: ExtractBody<Body>) => Promise<ExtractResponse<Responses>>
          : never;
      }
    : never;
};

type ExtractResponse<T> = T extends {
  200: { content: { "application/json": infer R } };
}
  ? R
  : T extends { 201: { content: { "application/json": infer R } } }
    ? R
    : never;

type ExtractBody<T> = T extends { content: { "application/json": infer B } }
  ? B
  : never;

// Usage
const api: TypedFetch<paths> = createApiClient();
const users = await api["/users"].get({ query: { page: 1, limit: 10 } });
const newUser = await api["/users"].post({
  name: "John",
  email: "john@example.com",
});
```

### GraphQL Integration with Code Generation

```typescript
// Generated from GraphQL schema
type Query = {
  user: (args: { id: string }) => User | null;
  users: (args?: {
    filter?: UserFilter;
    pagination?: PaginationInput;
  }) => UserConnection;
  me: () => User | null;
};

type Mutation = {
  createUser: (args: { input: CreateUserInput }) => CreateUserPayload;
  updateUser: (args: {
    id: string;
    input: UpdateUserInput;
  }) => UpdateUserPayload;
  deleteUser: (args: { id: string }) => DeleteUserPayload;
};

type Subscription = {
  userUpdated: (args: { userId: string }) => User;
  userCreated: () => User;
};

// Type-safe GraphQL client
class TypedGraphQLClient {
  constructor(private endpoint: string) {}

  async query<T extends keyof Query>(
    operation: T,
    variables: Parameters<Query[T]>[0],
    options?: RequestInit,
  ): Promise<ReturnType<Query[T]>> {
    const query = this.buildQuery(operation, variables);
    const response = await fetch(this.endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, variables }),
      ...options,
    });

    const result = await response.json();
    if (result.errors) {
      throw new GraphQLError(result.errors);
    }

    return result.data[operation];
  }

  async mutate<T extends keyof Mutation>(
    operation: T,
    variables: Parameters<Mutation[T]>[0],
  ): Promise<ReturnType<Mutation[T]>> {
    // Similar implementation for mutations
  }

  subscribe<T extends keyof Subscription>(
    operation: T,
    variables: Parameters<Subscription[T]>[0],
    callback: (data: ReturnType<Subscription[T]>) => void,
  ): () => void {
    // WebSocket subscription implementation
  }
}

// Usage with full type safety
const client = new TypedGraphQLClient("/graphql");

const user = await client.query("user", { id: "123" });
// user is typed as User | null

const users = await client.query("users", {
  filter: { name: "John" },
  pagination: { first: 10 },
});
// users is typed as UserConnection

const created = await client.mutate("createUser", {
  input: { name: "Jane", email: "jane@example.com" },
});
// created is typed as CreateUserPayload
```

### tRPC Integration Patterns

```typescript
// Shared API schema definition
import { z } from 'zod';
import { initTRPC } from '@trpc/server';

const t = initTRPC.create();

const UserSchema = z.object({
  id: z.string().uuid(),
  name: z.string().min(1),
  email: z.string().email(),
  createdAt: z.date(),
});

const CreateUserSchema = UserSchema.pick({ name: true, email: true });
const UpdateUserSchema = CreateUserSchema.partial();

export const userRouter = t.router({
  getById: t.procedure
    .input(z.object({ id: z.string().uuid() }))
    .query(async ({ input }) => {
      // Implementation
      return user; // Automatically typed as User
    }),

  list: t.procedure
    .input(z.object({
      page: z.number().min(1).default(1),
      limit: z.number().min(1).max(100).default(10),
      search: z.string().optional(),
    }))
    .query(async ({ input }) => {
      // Implementation returns { data: User[], total: number }
    }),

  create: t.procedure
    .input(CreateUserSchema)
    .mutation(async ({ input }) => {
      // Implementation
      return newUser; // Automatically typed as User
    }),

  update: t.procedure
    .input(z.object({
      id: z.string().uuid(),
      data: UpdateUserSchema
    }))
    .mutation(async ({ input }) => {
      // Implementation
    }),

  delete: t.procedure
    .input(z.object({ id: z.string().uuid() }))
    .mutation(async ({ input }) => {
      // Implementation
    }),
});

export const appRouter = t.router({
  user: userRouter,
  // Other routers...
});

export type AppRouter = typeof appRouter;

// Client-side usage with full type safety
import { createTRPCProxyClient, httpBatchLink } from '@trpc/client';
import type { AppRouter } from './server/router';

const trpc = createTRPCProxyClient<AppRouter>({
  links: [
    httpBatchLink({
      url: '/api/trpc',
    }),
  ],
});

// All of these are fully type-safe
const user = await trpc.user.getById.query({ id: '123' });
const users = await trpc.user.list.query({ page: 1, limit: 20, search: 'john' });
const created = await trpc.user.create.mutate({ name: 'Jane', email: 'jane@example.com' });
const updated = await trpc.user.update.mutate({
  id: '123',
  data: { name: 'Updated Name' }
});

// React Query integration
import { createTRPCReact } from '@trpc/react-query';

const api = createTRPCReact<AppRouter>();

function UserProfile({ userId }: { userId: string }) {
  const { data: user, isLoading, error } = api.user.getById.useQuery({ id: userId });
  const updateMutation = api.user.update.useMutation();

  if (isLoading) return <div>Loading...</div>;
  if (error) return <div>Error: {error.message}</div>;
  if (!user) return <div>User not found</div>;

  return (
    <div>
      <h1>{user.name}</h1>
      <p>{user.email}</p>
      <button onClick={() => updateMutation.mutate({
        id: userId,
        data: { name: 'New Name' }
      })}>
        Update Name
      </button>
    </div>
  );
}
```

## Project Configuration Patterns

### Monorepo with Project References

```json
// Root tsconfig.json
{
  "compilerOptions": {
    "target": "ES2022",
    "module": "ESNext",
    "moduleResolution": "bundler",
    "strict": true,
    "composite": true,
    "declaration": true,
    "declarationMap": true,
    "sourceMap": true,
    "incremental": true,
    "tsBuildInfoFile": ".tsbuildinfo"
  },
  "files": [],
  "references": [
    { "path": "./packages/shared" },
    { "path": "./packages/api" },
    { "path": "./packages/web" },
    { "path": "./packages/mobile" }
  ]
}
```

```json
// packages/shared/tsconfig.json
{
  "extends": "../../tsconfig.json",
  "compilerOptions": {
    "outDir": "dist",
    "rootDir": "src",
    "composite": true,
    "declaration": true,
    "declarationMap": true
  },
  "include": ["src/**/*"],
  "exclude": ["dist", "**/*.test.ts", "**/*.spec.ts"]
}
```

```json
// packages/api/tsconfig.json
{
  "extends": "../../tsconfig.json",
  "compilerOptions": {
    "outDir": "dist",
    "rootDir": "src",
    "composite": true
  },
  "include": ["src/**/*"],
  "references": [{ "path": "../shared" }]
}
```

### Advanced Compiler Options for 2026

```json
{
  "compilerOptions": {
    // Core settings
    "target": "ES2022",
    "module": "ESNext",
    "moduleResolution": "bundler",
    "lib": ["ES2022", "DOM", "DOM.Iterable"],

    // Strict type checking
    "strict": true,
    "noUncheckedIndexedAccess": true,
    "exactOptionalPropertyTypes": true,
    "noImplicitReturns": true,
    "noFallthroughCasesInSwitch": true,
    "noUncheckedSideEffectImports": true,

    // Module system
    "verbatimModuleSyntax": true,
    "allowImportingTsExtensions": true,
    "moduleDetection": "force",
    "isolatedModules": true,

    // Emit settings
    "noEmit": true, // Let bundler handle emission
    "importHelpers": true,
    "downlevelIteration": true,

    // Interop and compatibility
    "esModuleInterop": true,
    "allowSyntheticDefaultImports": true,
    "forceConsistentCasingInFileNames": true,

    // Performance and debugging
    "skipLibCheck": true,
    "incremental": true,
    "tsBuildInfoFile": ".tsbuildinfo",

    // Path mapping
    "baseUrl": ".",
    "paths": {
      "@/*": ["./src/*"],
      "@shared/*": ["../shared/src/*"],
      "#types/*": ["./types/*"],
      "~/*": ["./"]
    }
  },
  "include": ["src/**/*", "types/**/*"],
  "exclude": ["node_modules", "dist", "**/*.js", "**/*.test.ts", "**/*.spec.ts"]
}
```

### ESLint Integration for TypeScript

```json
// .eslintrc.json
{
  "extends": [
    "@typescript-eslint/recommended",
    "@typescript-eslint/recommended-requiring-type-checking"
  ],
  "parser": "@typescript-eslint/parser",
  "parserOptions": {
    "project": "./tsconfig.json"
  },
  "rules": {
    "@typescript-eslint/no-explicit-any": "error",
    "@typescript-eslint/no-unused-vars": "error",
    "@typescript-eslint/prefer-nullish-coalescing": "error",
    "@typescript-eslint/prefer-optional-chain": "error",
    "@typescript-eslint/strict-boolean-expressions": "error",
    "@typescript-eslint/consistent-type-imports": "error",
    "@typescript-eslint/consistent-type-definitions": ["error", "interface"],
    "@typescript-eslint/array-type": ["error", { "default": "array-simple" }],
    "@typescript-eslint/consistent-generic-constructors": "error"
  }
}
```

This reference provides comprehensive examples and patterns for modern TypeScript development in 2026, covering all the advanced features added to the TypeScript Engineer agent.

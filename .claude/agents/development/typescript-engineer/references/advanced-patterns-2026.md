# Advanced TypeScript Patterns (2026)

## Modern TypeScript 5.x Features

### Satisfies Operator

Type validation without widening:

```typescript
const config = {
  colors: { primary: "#ff0000", secondary: "#00ff00" },
  fonts: ["Arial", "Helvetica"],
} satisfies Record<string, unknown>;
// config.colors.primary is still '#ff0000', not string
```

Advanced satisfies patterns:

```typescript
// Theme configuration with strict typing
const theme = {
  colors: {
    primary: "#3b82f6",
    secondary: "#64748b",
    danger: "#ef4444",
  },
  spacing: {
    sm: "0.5rem",
    md: "1rem",
    lg: "1.5rem",
  },
} satisfies {
  colors: Record<string, `#${string}`>;
  spacing: Record<string, `${number}rem`>;
};

// Component props with satisfies
const buttonProps = {
  variant: "primary",
  size: "medium",
  disabled: false,
} satisfies Partial<ButtonProps>;
```

### Const Type Parameters

Improved generic inference:

```typescript
function createTuple<const T extends readonly unknown[]>(...args: T): T {
  return args;
}
const tuple = createTuple("a", 1, true); // Type: readonly ["a", 1, true]

// Advanced const parameter patterns
function createConfig<const T extends Record<string, unknown>>(config: T): T {
  return Object.freeze(config);
}

const apiConfig = createConfig({
  baseUrl: "https://api.example.com",
  timeout: 5000,
  retries: 3,
}); // Literal types preserved

// Const assertions with arrays
function defineRoutes<const T extends readonly RouteConfig[]>(routes: T): T {
  return routes;
}

const routes = defineRoutes([
  { path: "/home", component: "Home" },
  { path: "/about", component: "About" },
] as const);
```

### NoInfer Utility

Prevent inference in specific positions:

```typescript
function createState<T>(initial: T, transformer: (value: T) => NoInfer<T>): T {
  return transformer(initial);
}

// Real-world NoInfer patterns
declare function setProperty<T, K extends keyof T>(
  obj: T,
  key: K,
  value: NoInfer<T[K]>,
): void;

interface User {
  name: string;
  age: number;
}

const user: User = { name: "John", age: 30 };
setProperty(user, "age", 25); // OK
// setProperty(user, 'age', '25'); // Error: string not assignable to number

// NoInfer with function overloads
function createValidator<T>(
  schema: T,
  validator: (value: unknown) => value is NoInfer<T>,
): (input: unknown) => T | null {
  return (input) => (validator(input) ? (input as T) : null);
}
```

## Type-Level Testing Patterns

### Comprehensive Type Testing with expect-type

```typescript
import { expectType, expectNotType, expectAssignable, expectError } from "tsd";

// Basic type testing
expectType<string>(getUserName("123"));
expectNotType<any>(processUser(user));
expectAssignable<User>({ id: "1", name: "Test", email: "test@example.com" });

// Generic function testing
function identity<T>(value: T): T {
  return value;
}
expectType<number>(identity(42));
expectType<string>(identity("hello"));

// Complex type transformation testing
type Pick<T, K extends keyof T> = {
  [P in K]: T[P];
};

interface TestUser {
  id: string;
  name: string;
  email: string;
  age: number;
}

type UserBasic = Pick<TestUser, "id" | "name">;
expectType<{ id: string; name: string }>(undefined as any as UserBasic);
expectNotType<{ id: string; name: string; email: string }>(
  undefined as any as UserBasic,
);

// Conditional type testing
type IsString<T> = T extends string ? true : false;
expectType<true>(undefined as any as IsString<string>);
expectType<false>(undefined as any as IsString<number>);

// Union type narrowing tests
type AsyncState<T> =
  | { status: "loading" }
  | { status: "error"; error: string }
  | { status: "success"; data: T };

const successState: AsyncState<User> = { status: "success", data: user };
if (successState.status === "success") {
  expectType<User>(successState.data);
}

// Error case testing
expectError(() => {
  const invalid: string = 123; // Should be a type error
});
```

### Advanced Type Testing Scenarios

```typescript
// Test type inference with complex generics
function createAPI<TRoutes extends Record<string, any>>(routes: TRoutes) {
  return {
    call: <K extends keyof TRoutes>(route: K): Promise<TRoutes[K]> => {
      return Promise.resolve(routes[route]);
    },
  };
}

const api = createAPI({
  getUser: { id: string, name: string },
  getPosts: Array<{ id: string; title: string }>,
});

expectType<Promise<{ id: string; name: string }>>(api.call("getUser"));
expectType<Promise<Array<{ id: string; title: string }>>>(api.call("getPosts"));

// Test branded types
type UserId = string & { __brand: "UserId" };
type PostId = string & { __brand: "PostId" };

function getUserById(id: UserId): User {
  return user;
}
function getPostById(id: PostId): Post {
  return post;
}

const userId = "user-123" as UserId;
const postId = "post-456" as PostId;

expectType<User>(getUserById(userId));
expectType<Post>(getPostById(postId));
expectError(getUserById(postId)); // Should error - wrong brand
```

## API Integration Types

### OpenAPI Code Generation Patterns

```typescript
// Generated from OpenAPI spec
interface paths {
  "/users/{id}": {
    get: operations["getUserById"];
    put: operations["updateUser"];
    delete: operations["deleteUser"];
  };
  "/users": {
    get: operations["getUsers"];
    post: operations["createUser"];
  };
}

interface operations {
  getUserById: {
    parameters: { path: { id: string } };
    responses: { 200: { content: { "application/json": User } } };
  };
  updateUser: {
    parameters: { path: { id: string } };
    requestBody: { content: { "application/json": Partial<User> } };
    responses: { 200: { content: { "application/json": User } } };
  };
  createUser: {
    requestBody: { content: { "application/json": CreateUserRequest } };
    responses: { 201: { content: { "application/json": User } } };
  };
}

type ApiResponse<T> = {
  data: T;
  status: number;
  headers: Record<string, string>;
  meta?: {
    pagination?: {
      page: number;
      limit: number;
      total: number;
    };
  };
};

interface TypedFetch<TPaths extends Record<string, any>> {
  <
    TPath extends keyof TPaths,
    TMethod extends keyof TPaths[TPath],
    TOperation extends TPaths[TPath][TMethod],
  >(
    path: TPath,
    method: TMethod,
    options?: TOperation extends { parameters: infer P } ? P : never,
  ): Promise<
    TOperation extends {
      responses: { 200: { content: { "application/json": infer R } } };
    }
      ? R
      : unknown
  >;
}

function createApiClient<T extends paths>(): TypedFetch<T> {
  return async (path, method, options) => {
    // Implementation with full type safety
    const url = typeof path === "string" ? path : String(path);
    const response = await fetch(url, {
      method: String(method).toUpperCase(),
      body: options ? JSON.stringify(options) : undefined,
      headers: { "Content-Type": "application/json" },
    });
    return response.json();
  };
}

// Usage with full type safety
const client = createApiClient<paths>();
const user = await client("/users/{id}", "get", { path: { id: "123" } });
// user is typed as User

const updatedUser = await client("/users/{id}", "put", {
  path: { id: "123" },
  requestBody: { content: { "application/json": { name: "New Name" } } },
});
```

### GraphQL Type Integration

```typescript
// Generated from GraphQL schema
type Query = {
  user: (args: { id: string }) => Promise<User | null>;
  users: (args?: { limit?: number; offset?: number }) => Promise<User[]>;
  post: (args: { id: string }) => Promise<Post | null>;
  posts: (args?: { authorId?: string }) => Promise<Post[]>;
};

type Mutation = {
  createUser: (args: { input: UserInput }) => Promise<User>;
  updateUser: (args: {
    id: string;
    input: Partial<UserInput>;
  }) => Promise<User>;
  deleteUser: (args: { id: string }) => Promise<boolean>;
  createPost: (args: { input: PostInput }) => Promise<Post>;
};

// Type-safe GraphQL client
const typedQuery = <T extends keyof Query>(
  query: T,
  variables: Parameters<Query[T]>[0],
): ReturnType<Query[T]> => {
  // Implementation with GraphQL execution
  return executeGraphQL(query, variables) as ReturnType<Query[T]>;
};

// Advanced GraphQL patterns
type GraphQLResponse<T> = {
  data?: T;
  errors?: Array<{
    message: string;
    path?: string[];
    extensions?: Record<string, unknown>;
  }>;
};

interface TypedGraphQLClient {
  query<T extends keyof Query>(
    operation: T,
    variables: Parameters<Query[T]>[0],
  ): Promise<GraphQLResponse<Awaited<ReturnType<Query[T]>>>>;

  mutate<T extends keyof Mutation>(
    operation: T,
    variables: Parameters<Mutation[T]>[0],
  ): Promise<GraphQLResponse<Awaited<ReturnType<Mutation[T]>>>>;
}

// Subscription types
type Subscription = {
  userUpdated: (args: { id: string }) => AsyncIterable<User>;
  postCreated: (args?: { authorId?: string }) => AsyncIterable<Post>;
};

// Real-time subscriptions with type safety
const subscription = createSubscription<Subscription>();
for await (const update of subscription.userUpdated({ id: "123" })) {
  // update is typed as User
  console.log("User updated:", update);
}
```

### tRPC Integration Patterns

```typescript
// Server-side router definition
const userRouter = t.router({
  getById: t.procedure
    .input(z.object({ id: z.string() }))
    .query(async ({ input }) => {
      return await getUserById(input.id);
    }),

  create: t.procedure
    .input(
      z.object({
        name: z.string(),
        email: z.string().email(),
        age: z.number().min(0),
      }),
    )
    .mutation(async ({ input }) => {
      return await createUser(input);
    }),

  update: t.procedure
    .input(
      z.object({
        id: z.string(),
        data: z.object({
          name: z.string().optional(),
          email: z.string().email().optional(),
          age: z.number().min(0).optional(),
        }),
      }),
    )
    .mutation(async ({ input }) => {
      return await updateUser(input.id, input.data);
    }),
});

const appRouter = t.router({
  user: userRouter,
  post: postRouter,
});

type AppRouter = typeof appRouter;

// Client-side with full type safety
const api = trpc.createClient<AppRouter>({
  links: [
    httpBatchLink({
      url: "/api/trpc",
      headers: async () => ({
        authorization: `Bearer ${getToken()}`,
      }),
    }),
  ],
});

// Fully type-safe RPC calls
const user = await api.user.getById.query({ id: "123" });
// user is typed as User

const created = await api.user.create.mutate({
  name: "John Doe",
  email: "john@example.com",
  age: 30,
});
// created is typed as User

// React Query integration
const { data: users, isLoading } = api.user.getAll.useQuery();
const createUserMutation = api.user.create.useMutation({
  onSuccess: () => {
    // Invalidate and refetch
    utils.user.getAll.invalidate();
  },
});

// Batch operations
const [user1, user2] = await Promise.all([
  api.user.getById.query({ id: "1" }),
  api.user.getById.query({ id: "2" }),
]);
```

## Advanced Configuration

### Project References for Monorepos

```json
{
  "compilerOptions": {
    "composite": true,
    "incremental": true,
    "declaration": true,
    "declarationMap": true,
    "tsBuildInfoFile": "./dist/.tsbuildinfo"
  },
  "references": [
    { "path": "../shared", "prepend": false },
    { "path": "../utils", "prepend": false },
    { "path": "../types", "prepend": true }
  ],
  "include": ["src/**/*"],
  "exclude": ["src/**/*.test.ts", "src/**/*.spec.ts"]
}
```

### Enhanced Strict Mode Options

Modern TypeScript configuration for maximum safety:

```json
{
  "compilerOptions": {
    // Core strict options
    "strict": true,
    "noUncheckedIndexedAccess": true,
    "exactOptionalPropertyTypes": true,

    // Module options
    "verbatimModuleSyntax": true,
    "allowImportingTsExtensions": true,
    "noEmit": true,
    "moduleResolution": "bundler",

    // Advanced checking
    "noImplicitOverride": true,
    "noImplicitReturns": true,
    "noFallthroughCasesInSwitch": true,
    "noUncheckedSideEffectImports": true,

    // Performance optimizations
    "skipLibCheck": true,
    "skipDefaultLibCheck": true,
    "assumeChangesOnlyAffectDirectDependencies": true
  }
}
```

### Advanced Path Mapping

Comprehensive path resolution:

```json
{
  "compilerOptions": {
    "baseUrl": ".",
    "paths": {
      // Main application paths
      "@/*": ["./src/*"],
      "@components/*": ["./src/components/*"],
      "@pages/*": ["./src/pages/*"],
      "@utils/*": ["./src/utils/*"],
      "@hooks/*": ["./src/hooks/*"],
      "@store/*": ["./src/store/*"],

      // Shared packages (monorepo)
      "@shared/*": ["../shared/src/*"],
      "@ui/*": ["../packages/ui/src/*"],
      "@api/*": ["../packages/api/src/*"],

      // Type-only imports
      "#types/*": ["./types/*"],
      "#constants/*": ["./src/constants/*"],

      // Asset imports
      "~/*": ["./"],
      "@assets/*": ["./src/assets/*"],
      "@public/*": ["./public/*"],

      // Testing utilities
      "@test/*": ["./test/*"],
      "@mocks/*": ["./src/__mocks__/*"]
    }
  }
}
```

## Performance and Bundle Analysis

### Bundle Size Optimization

```typescript
// Dynamic imports for code splitting
const LazyComponent = lazy(() => import("./HeavyComponent"));

// Tree-shaking friendly exports
export { default as Button } from "./Button";
export { default as Input } from "./Input";
// Instead of: export * from './components';

// Type-only imports (zero runtime cost)
import type { User } from "./types";
import type { ComponentProps } from "react";

// Conditional type loading
type ConditionalType<T extends boolean> = T extends true
  ? import("./heavy-types").HeavyType
  : import("./light-types").LightType;
```

### Build Performance Optimization

```json
{
  "compilerOptions": {
    // Speed up compilation
    "incremental": true,
    "tsBuildInfoFile": "./.tsbuildinfo",

    // Skip lib checking for faster builds
    "skipLibCheck": true,
    "skipDefaultLibCheck": true,

    // Optimize module resolution
    "moduleResolution": "bundler",
    "allowSyntheticDefaultImports": true,

    // Enable project references
    "composite": true,
    "declaration": true,

    // Optimize for build tools
    "isolatedModules": true,
    "verbatimModuleSyntax": true
  },

  // TypeScript project references
  "references": [{ "path": "./packages/core" }, { "path": "./packages/utils" }],

  // Exclude unnecessary files
  "exclude": [
    "node_modules",
    "dist",
    "**/*.test.ts",
    "**/*.spec.ts",
    "**/*.stories.ts"
  ]
}
```

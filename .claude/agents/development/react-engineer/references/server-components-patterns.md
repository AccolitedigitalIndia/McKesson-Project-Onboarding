# React Server Components Reference (2026)

## Comprehensive Server vs Client Component Patterns

### Server Component Examples

#### Data Fetching with Direct Database Access

```typescript
// Can access database directly in server components
import { db } from '@/lib/database';

async function UserProfile({ userId }: { userId: string }) {
  // Direct database access - no API layer needed
  const user = await db.user.findUnique({
    where: { id: userId },
    include: { posts: true, followers: true }
  });

  if (!user) {
    return <div>User not found</div>;
  }

  return (
    <div>
      <h1>{user.name}</h1>
      <p>Posts: {user.posts.length}</p>
      <p>Followers: {user.followers.length}</p>
      <UserPosts posts={user.posts} />
    </div>
  );
}

// Nested server component
async function UserPosts({ posts }: { posts: Post[] }) {
  return (
    <section>
      <h2>Recent Posts</h2>
      {posts.map(post => (
        <article key={post.id}>
          <h3>{post.title}</h3>
          <p>{post.excerpt}</p>
          <time>{post.createdAt.toDateString()}</time>
        </article>
      ))}
    </section>
  );
}
```

#### File System Access

```typescript
import fs from 'fs/promises';
import path from 'path';

// Server components can access file system
async function BlogPostList() {
  const postsDirectory = path.join(process.cwd(), 'content/posts');
  const filenames = await fs.readdir(postsDirectory);

  const posts = await Promise.all(
    filenames.map(async (filename) => {
      const content = await fs.readFile(
        path.join(postsDirectory, filename),
        'utf8'
      );
      const { data, content: body } = parseFrontmatter(content);
      return { filename, ...data, body };
    })
  );

  return (
    <div>
      <h1>Blog Posts</h1>
      {posts.map(post => (
        <BlogPostPreview key={post.filename} post={post} />
      ))}
    </div>
  );
}
```

### Client Component Examples

#### Interactive UI Components

```typescript
'use client'
import { useState, useEffect } from 'react';

function SearchBar({ onSearch }: { onSearch: (query: string) => void }) {
  const [query, setQuery] = useState('');
  const [isSearching, setIsSearching] = useState(false);

  // useEffect and useState require 'use client'
  useEffect(() => {
    const timeoutId = setTimeout(() => {
      if (query.trim()) {
        setIsSearching(true);
        onSearch(query);
        setIsSearching(false);
      }
    }, 300);

    return () => clearTimeout(timeoutId);
  }, [query, onSearch]);

  return (
    <div>
      <input
        type="search"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        placeholder="Search..."
        disabled={isSearching}
      />
      {isSearching && <span>Searching...</span>}
    </div>
  );
}

function ShoppingCart() {
  const [items, setItems] = useState<CartItem[]>([]);

  const addItem = (product: Product) => {
    setItems(prev => [...prev, { ...product, quantity: 1 }]);
  };

  const removeItem = (productId: string) => {
    setItems(prev => prev.filter(item => item.id !== productId));
  };

  return (
    <div>
      <h2>Shopping Cart ({items.length})</h2>
      {items.map(item => (
        <div key={item.id}>
          <span>{item.name} x {item.quantity}</span>
          <button onClick={() => removeItem(item.id)}>Remove</button>
        </div>
      ))}
    </div>
  );
}
```

#### Browser API Usage

```typescript
'use client'
import { useState, useEffect } from 'react';

function GeolocationComponent() {
  const [location, setLocation] = useState<GeolocationPosition | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    // Browser APIs require 'use client'
    if (!navigator.geolocation) {
      setError('Geolocation is not supported by this browser');
      return;
    }

    navigator.geolocation.getCurrentPosition(
      (position) => setLocation(position),
      (err) => setError(err.message)
    );
  }, []);

  if (error) return <div>Error: {error}</div>;
  if (!location) return <div>Getting your location...</div>;

  return (
    <div>
      <p>Latitude: {location.coords.latitude}</p>
      <p>Longitude: {location.coords.longitude}</p>
    </div>
  );
}

function LocalStorageComponent() {
  const [theme, setTheme] = useState('light');

  useEffect(() => {
    // localStorage access requires 'use client'
    const savedTheme = localStorage.getItem('theme') || 'light';
    setTheme(savedTheme);
  }, []);

  const toggleTheme = () => {
    const newTheme = theme === 'light' ? 'dark' : 'light';
    setTheme(newTheme);
    localStorage.setItem('theme', newTheme);
  };

  return (
    <button onClick={toggleTheme}>
      Current theme: {theme}
    </button>
  );
}
```

## Advanced Composition Patterns

### Server-Client Boundary Optimization

#### Pattern 1: Container/Presentational with RSC

```typescript
// Server Container - fetches data, no client JavaScript
async function UserContainer({ userId }: { userId: string }) {
  const user = await fetchUser(userId);
  const posts = await fetchUserPosts(userId);

  return (
    <UserLayout user={user}>
      <UserPosts posts={posts} />
      <UserInteractions userId={userId} />
    </UserLayout>
  );
}

// Server Presentational - renders data, no JavaScript
function UserPosts({ posts }: { posts: Post[] }) {
  return (
    <section>
      {posts.map(post => (
        <article key={post.id}>
          <h3>{post.title}</h3>
          <p>{post.content}</p>
          <PostInteractions postId={post.id} />
        </article>
      ))}
    </section>
  );
}

// Client Interactive - handles user actions
'use client'
function PostInteractions({ postId }: { postId: string }) {
  const [liked, setLiked] = useState(false);
  const [bookmarked, setBookmarked] = useState(false);

  return (
    <div>
      <button onClick={() => setLiked(!liked)}>
        {liked ? '❤️' : '🤍'} Like
      </button>
      <button onClick={() => setBookmarked(!bookmarked)}>
        {bookmarked ? '🔖' : '📑'} Bookmark
      </button>
    </div>
  );
}
```

#### Pattern 2: Slots for Layout Composition

```typescript
// Server Layout component
async function DashboardLayout({
  header,
  sidebar,
  content,
  footer
}: {
  header: React.ReactNode;
  sidebar: React.ReactNode;
  content: React.ReactNode;
  footer: React.ReactNode;
}) {
  // Can fetch layout-specific data on server
  const navigationData = await fetchNavigationData();

  return (
    <div className="dashboard-layout">
      <nav>
        <ServerNavigation data={navigationData} />
        {header}
      </nav>
      <div className="main-area">
        <aside>{sidebar}</aside>
        <main>{content}</main>
      </div>
      <footer>{footer}</footer>
    </div>
  );
}

// Usage - mix server and client components
function UserDashboardPage({ userId }: { userId: string }) {
  return (
    <DashboardLayout
      header={<UserStatus userId={userId} />}
      sidebar={
        <>
          <ServerSidebarNav />
          <ClientChatWidget />
        </>
      }
      content={
        <Suspense fallback={<ContentSkeleton />}>
          <UserDashboardContent userId={userId} />
        </Suspense>
      }
      footer={<ServerFooter />}
    />
  );
}
```

### Pattern 3: Data Fetching with Parallel Loading

```typescript
// Parallel data fetching in server components
async function UserDashboard({ userId }: { userId: string }) {
  // Fetch multiple data sources in parallel
  const userData = getUserData(userId);
  const analyticsData = getAnalytics(userId);
  const notificationsData = getNotifications(userId);

  // Wait for all data
  const [user, analytics, notifications] = await Promise.all([
    userData,
    analyticsData,
    notificationsData
  ]);

  return (
    <div>
      <UserHeader user={user} />
      <div className="dashboard-grid">
        <AnalyticsPanel data={analytics} />
        <NotificationsPanel notifications={notifications} />
        <UserActivity userId={userId} />
      </div>
    </div>
  );
}

// Individual sections can have their own async data
async function UserActivity({ userId }: { userId: string }) {
  const activities = await fetchRecentActivity(userId);

  return (
    <section>
      <h2>Recent Activity</h2>
      {activities.map(activity => (
        <ActivityItem
          key={activity.id}
          activity={activity}
        />
      ))}
    </section>
  );
}
```

## Streaming and Suspense Patterns

### Granular Loading States

```typescript
function BlogPage() {
  return (
    <div>
      {/* Immediately available */}
      <BlogHeader />

      {/* Stream in different sections independently */}
      <div className="blog-content">
        <Suspense fallback={<ArticleListSkeleton />}>
          <ArticleList />
        </Suspense>

        <aside>
          <Suspense fallback={<SidebarSkeleton />}>
            <PopularArticles />
          </Suspense>

          <Suspense fallback={<TagsSkeleton />}>
            <TagCloud />
          </Suspense>
        </aside>
      </div>

      <Suspense fallback={<CommentsSkeleton />}>
        <CommentsSection />
      </Suspense>
    </div>
  );
}

// Each suspended component fetches independently
async function ArticleList() {
  const articles = await fetchArticles(); // Fast query
  return (
    <div>
      {articles.map(article => (
        <ArticleCard key={article.id} article={article} />
      ))}
    </div>
  );
}

async function PopularArticles() {
  const popular = await fetchPopularArticles(); // Slower analytics query
  return (
    <div>
      <h3>Popular This Week</h3>
      {popular.map(article => (
        <PopularArticleCard key={article.id} article={article} />
      ))}
    </div>
  );
}

async function CommentsSection() {
  const comments = await fetchComments(); // Even slower query
  return (
    <div>
      <h3>Recent Comments</h3>
      {comments.map(comment => (
        <CommentCard key={comment.id} comment={comment} />
      ))}
    </div>
  );
}
```

### Progressive Enhancement Pattern

```typescript
function ProductPage({ productId }: { productId: string }) {
  return (
    <div>
      {/* Core product info - fast, crucial */}
      <Suspense fallback={<ProductInfoSkeleton />}>
        <ProductInfo productId={productId} />
      </Suspense>

      {/* Enhanced features - can load slower */}
      <Suspense fallback={<div>Loading reviews...</div>}>
        <ProductReviews productId={productId} />
      </Suspense>

      <Suspense fallback={<div>Loading recommendations...</div>}>
        <RelatedProducts productId={productId} />
      </Suspense>

      {/* Interactive features - client components */}
      <ClientProductActions productId={productId} />
    </div>
  );
}

'use client'
function ClientProductActions({ productId }: { productId: string }) {
  const [quantity, setQuantity] = useState(1);
  const [isInCart, setIsInCart] = useState(false);

  const addToCart = async () => {
    await addProductToCart(productId, quantity);
    setIsInCart(true);
  };

  return (
    <div>
      <input
        type="number"
        value={quantity}
        onChange={(e) => setQuantity(parseInt(e.target.value))}
        min="1"
      />
      <button onClick={addToCart} disabled={isInCart}>
        {isInCart ? 'Added to Cart' : 'Add to Cart'}
      </button>
    </div>
  );
}
```

## Error Handling Patterns

### Server Component Error Boundaries

```typescript
// Error boundary for server component errors
function ProductPageErrorBoundary({ children }: { children: React.ReactNode }) {
  return (
    <ErrorBoundary
      fallback={({ error }) => (
        <div>
          <h2>Something went wrong loading the product</h2>
          <p>Please try refreshing the page</p>
          <details>
            <summary>Error details</summary>
            <pre>{error.message}</pre>
          </details>
        </div>
      )}
    >
      {children}
    </ErrorBoundary>
  );
}

// Server component with error handling
async function ProductData({ productId }: { productId: string }) {
  try {
    const product = await fetchProduct(productId);

    if (!product) {
      return <ProductNotFound productId={productId} />;
    }

    return <ProductDisplay product={product} />;
  } catch (error) {
    // Server-side error - will be caught by error boundary
    throw new Error(`Failed to load product ${productId}: ${error.message}`);
  }
}

// Graceful fallbacks
function ProductNotFound({ productId }: { productId: string }) {
  return (
    <div>
      <h1>Product not found</h1>
      <p>Product with ID "{productId}" doesn't exist or has been removed.</p>
      <Link href="/products">← Back to all products</Link>
    </div>
  );
}
```

## Performance Optimizations

### Minimize Client Bundle

```typescript
// ❌ Bad - entire component becomes client component
'use client'
function BlogPost({ post }: { post: Post }) {
  const [liked, setLiked] = useState(false);

  return (
    <article>
      <h1>{post.title}</h1>
      <div>{post.content}</div>
      <button onClick={() => setLiked(!liked)}>
        {liked ? '❤️' : '🤍'}
      </button>
    </article>
  );
}

// ✅ Good - only interactive part is client component
function BlogPost({ post }: { post: Post }) {
  return (
    <article>
      <h1>{post.title}</h1>
      <div>{post.content}</div>
      <LikeButton />
    </article>
  );
}

'use client'
function LikeButton() {
  const [liked, setLiked] = useState(false);

  return (
    <button onClick={() => setLiked(!liked)}>
      {liked ? '❤️' : '🤍'}
    </button>
  );
}
```

### Smart Data Fetching

```typescript
// ❌ Waterfall - slower
async function UserProfile({ userId }: { userId: string }) {
  const user = await fetchUser(userId);
  const posts = await fetchUserPosts(userId); // Waits for user
  const followers = await fetchUserFollowers(userId); // Waits for posts

  // Renders after all 3 requests complete
}

// ✅ Parallel - faster
async function UserProfile({ userId }: { userId: string }) {
  const [user, posts, followers] = await Promise.all([
    fetchUser(userId),
    fetchUserPosts(userId),
    fetchUserFollowers(userId)
  ]);

  // Renders after slowest request completes
}

// ✅ Streaming - best UX
function UserProfile({ userId }: { userId: string }) {
  return (
    <div>
      <Suspense fallback={<UserSkeleton />}>
        <UserInfo userId={userId} />
      </Suspense>

      <Suspense fallback={<PostsSkeleton />}>
        <UserPosts userId={userId} />
      </Suspense>

      <Suspense fallback={<FollowersSkeleton />}>
        <UserFollowers userId={userId} />
      </Suspense>
    </div>
  );
}
```

## Common Pitfalls and Solutions

### Context Usage Across Boundaries

```typescript
// ❌ Don't do this - context doesn't work across server/client boundary
const UserContext = createContext();

function ServerComponent() {
  return (
    <UserContext.Provider value={user}>
      <ClientComponent /> {/* Won't receive context */}
    </UserContext.Provider>
  );
}

// ✅ Do this - pass data as props
function ServerComponent() {
  return <ClientComponent user={user} />;
}

'use client'
function ClientComponent({ user }: { user: User }) {
  // Use user prop instead of context
}
```

### Serialization Issues

```typescript
// ❌ Bad - functions and dates don't serialize
function ServerComponent() {
  const user = {
    name: 'John',
    createdAt: new Date(), // Won't serialize correctly
    onClick: () => {}, // Functions can't be passed
  };

  return <ClientComponent user={user} />; // Error
}

// ✅ Good - only pass serializable data
function ServerComponent() {
  const user = {
    name: 'John',
    createdAt: new Date().toISOString(), // String instead of Date
  };

  return <ClientComponent user={user} onUserClick={handleUserClick} />;
}

// Define event handlers in client component
'use client'
function ClientComponent({ user }: { user: SerializableUser }) {
  const handleClick = () => {
    // Handle interaction on client
  };

  return <button onClick={handleClick}>{user.name}</button>;
}
```

### Over-using 'use client'

```typescript
// ❌ Bad - unnecessary client components
'use client'
function ProductList({ products }: { products: Product[] }) {
  // No state, no interactivity needed
  return (
    <div>
      {products.map(product => (
        <ProductCard key={product.id} product={product} />
      ))}
    </div>
  );
}

// ✅ Good - server component for static content
function ProductList({ products }: { products: Product[] }) {
  return (
    <div>
      {products.map(product => (
        <ProductCard key={product.id} product={product} />
      ))}
    </div>
  );
}

// Only add 'use client' when interactivity is needed
'use client'
function AddToCartButton({ productId }: { productId: string }) {
  const [isLoading, setIsLoading] = useState(false);

  const handleAddToCart = async () => {
    setIsLoading(true);
    await addToCart(productId);
    setIsLoading(false);
  };

  return (
    <button onClick={handleAddToCart} disabled={isLoading}>
      {isLoading ? 'Adding...' : 'Add to Cart'}
    </button>
  );
}
```

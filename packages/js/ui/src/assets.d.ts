// Author: Mehzabeen Malik
//
// SVG files from @mckesson/design-tokens/icons are imported as URLs. The apps' bundler (Vite)
// resolves them; tsc leaves the import in dist as it is.
declare module "*.svg" {
  const src: string;
  export default src;
}

import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";
import { clerkMiddleware, createRouteMatcher } from "@clerk/nextjs/server";

const isPublicRoute = createRouteMatcher(["/sign-in(.*)", "/sign-up(.*)", "/"]);
const demoMode = !process.env.NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY;

export default demoMode
  ? function middleware(_request: NextRequest) {
      return NextResponse.next();
    }
  : clerkMiddleware(async (auth, request) => {
      if (!isPublicRoute(request)) {
        auth().protect();
      }
    });

export const config = {
  matcher: ["/((?!.+\\.[\\w]+$|_next).*)"],
};

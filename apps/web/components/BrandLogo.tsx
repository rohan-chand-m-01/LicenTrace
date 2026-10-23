import Image from "next/image";
import { cn } from "@/lib/utils";

export function BrandLogo({
  className,
  inverted = false,
  priority = false,
}: {
  className?: string;
  inverted?: boolean;
  priority?: boolean;
}) {
  return (
    <span className={cn("relative inline-block aspect-[3/1] overflow-hidden", className)}>
      <Image
        src="/licentrace_logo.png"
        alt="LicenTrace"
        fill
        priority={priority}
        sizes="(max-width: 640px) 80vw, 450px"
        className={cn("scale-[1.14] object-cover", !inverted && "brightness-0")}
      />
    </span>
  );
}

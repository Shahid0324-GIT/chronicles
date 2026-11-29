import type { Picture } from "@/features/search/model";

/** A picture loaded from the site that hosts it. */
export function Art({
  picture,
  alt = "",
  className,
}: {
  picture: Picture;
  alt?: string;
  className?: string;
}) {
  return (
    // Shown from its host and never copied, so the image optimiser is not used.
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={picture.url}
      alt={alt}
      className={className}
      loading="lazy"
      referrerPolicy="no-referrer"
    />
  );
}

/** The framed picture beside a title, linked to where it comes from. */
export function Plate({ picture, name }: { picture: Picture; name: string }) {
  return (
    <figure className="guide-plate">
      <Art picture={picture} alt={name} />
      <figcaption>
        <a href={picture.page} rel="noreferrer" target="_blank">
          Picture: {picture.credit}
        </a>
      </figcaption>
    </figure>
  );
}

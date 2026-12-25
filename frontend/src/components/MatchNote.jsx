/**
 * Says when a price is not for the very product in the basket.
 *
 * Chains sell one item under several barcodes and names, so a branch may be
 * priced by a product of the same name, or by the closest one it has. The second
 * names that product: only the shopper can tell whether it will do.
 */
export default function MatchNote({ item, className = '' }) {
  if (!item?.found) return null
  if (item.match === 'similar') {
    return (
      <span className={`block whitespace-normal break-words text-[0.6875rem] font-medium leading-tight text-alert ${className}`}>
        {item.matched_name ? `מוצר דומה: ${item.matched_name}` : 'מוצר דומה'}
      </span>
    )
  }
  if (item.match === 'same_name') {
    return (
      <span className={`block whitespace-normal text-[0.6875rem] font-medium leading-tight text-mute ${className}`}>
        אותו שם, ברקוד אחר
      </span>
    )
  }
  return null
}

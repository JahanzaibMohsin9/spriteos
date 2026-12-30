import recording from '../standby/recording.json'

const LIVE = 'https://spriteos-control-cap6l.sprites.app'

export function StandbyNote() {
  const made = new Date(recording.made_at * 1000).toLocaleDateString('en-GB', {
    day: 'numeric',
    month: 'long',
    year: 'numeric',
  })
  return (
    <p className="standby">
      This is a recording, not the live computer. Everything here really happened on it on {made}.{' '}
      <a href={LIVE}>Open the live one</a>
    </p>
  )
}

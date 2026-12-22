import {makeScene2D, Circle, Txt} from '@motion-canvas/2d';
import {createRef, waitFor, all} from '@motion-canvas/core';

export default makeScene2D(function* (view) {
  const circle = createRef<Circle>();
  const label = createRef<Txt>();

  view.add(
    <>
      <Circle
        ref={circle}
        size={120}
        fill={'#6c63ff'}
        opacity={0}
      />
      <Txt
        ref={label}
        text="Motion Canvas Works"
        fontSize={48}
        fill={'white'}
        opacity={0}
      />
    </>,
  );

  yield* all(
    circle().opacity(1, 1),
    label().opacity(1, 1),
  );
  yield* circle().size(200, 1);
  yield* waitFor(1);
});

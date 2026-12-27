import pygame

from src.application import GameApplication
from settings import FPS, WINDOW_TITLE


def main() -> None:
    pygame.init()
    pygame.display.set_caption(WINDOW_TITLE)
    clock = pygame.time.Clock()
    application = GameApplication()
    running = True

    while running:
        dt = min(clock.tick(FPS) / 1000.0, 0.05)

        for event in pygame.event.get():
            running = application.handle_event(event) and running

        application.update(dt)
        application.draw()
        pygame.display.flip()

    if application.game is not None:
        application._save_game()
        application._close_game()
    pygame.quit()


if __name__ == "__main__":
    main()
